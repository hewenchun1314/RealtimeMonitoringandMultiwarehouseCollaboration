"""Resolve existing project configuration and fence the Orca pilot's ZenTao scope."""

import json
import os
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
FORMAL_PROJECT_CONFIG = ROOT / '.agents/zentao-project.json'
LEGACY_SCRIPTS = ROOT / '.agents/skills/zentao-autodelivery/scripts'
sys.path.insert(0, str(LEGACY_SCRIPTS))

from intake_scope import matches_source, object_id
from monitor_intake import eligible, normalized, pages
from outbox import OriginalItemRemote
from task_remote import ZenTaoError, get_remote


ITEM_TYPES = {'bug': 'bugs', 'story': 'stories'}
IDENTITY = re.compile(r'(bug|story):([1-9][0-9]*)')
OPERATION = re.compile(r'[A-Za-z0-9_.:-]+')


def load_object(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise ValueError(f'Cannot read JSON configuration: {path}') from exc
    if not isinstance(value, dict):
        raise ValueError(f'Expected JSON object: {path}')
    return value


def workspace_paths(config, path):
    return {key: (path.parent / config['workspaces'][key]).resolve()
            for key in ('requirement', 'frontend', 'backend')}


def absolute_path(value, label):
    if not isinstance(value, str) or not value.strip() or not Path(value).is_absolute():
        raise ValueError(f'{label} requires an explicit absolute path')
    return Path(value).resolve()


def overlaps(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def get_project_id(session, name):
    matching = [item['id'] for item in pages(session, '/projects', 'projects', [])
                if item.get('name') == name]
    if len(matching) != 1:
        raise ValueError('Configured ZenTao project is not uniquely identifiable')
    return object_id(matching[0])


class Project:
    def __init__(self, config_path=None, profile_path=None):
        base = config_path or os.getenv('ORCA_PROJECT_CONFIG') or FORMAL_PROJECT_CONFIG
        pilot = profile_path or os.getenv('ORCA_DELIVERY_PROFILE')
        if not pilot:
            raise ValueError('Set ORCA_DELIVERY_PROFILE or specify a dedicated Orca pilot profile')
        self.config_path = Path(base).expanduser().resolve()
        self.profile_path = Path(pilot).expanduser().resolve()
        self.config = load_object(self.config_path)
        self.profile = load_object(self.profile_path)
        self.formal = (load_object(FORMAL_PROJECT_CONFIG)
                       if self.config_path != FORMAL_PROJECT_CONFIG else self.config)
        self.workspaces = workspace_paths(self.config, self.config_path)
        self.requirements = self.workspaces['requirement']
        self.state_dir = absolute_path(self.profile.get('state_dir'), 'Orca state_dir')
        self.pilot_scope = self.profile.get('zentao')
        if not isinstance(self.pilot_scope, dict):
            raise ValueError('Orca profile requires a zentao scope')
        self.project_id = object_id(self.pilot_scope.get('project_id'))
        if self.project_id == '0':
            raise ValueError('Orca profile requires a nonzero ZenTao project ID')
        self.title_prefix = self.pilot_scope.get('title_prefix')
        if not isinstance(self.title_prefix, str) or not self.title_prefix.strip():
            raise ValueError('Orca profile requires an explicit title prefix')
        self.assignees = self.pilot_scope.get('assignees')
        if not isinstance(self.assignees, list) or not self.assignees or not all(
                isinstance(assignee, str) for assignee in self.assignees):
            raise ValueError('Orca profile requires an explicit assignee list')
        identities = self.pilot_scope.get('identity_allowlist')
        if not isinstance(identities, list) or not all(
                isinstance(value, str) and IDENTITY.fullmatch(value) for value in identities):
            raise ValueError('Orca profile requires exact bug:ID or story:ID entries')
        if len(identities) != len(set(identities)):
            raise ValueError('Orca profile contains duplicate ticket identity')
        self.identities = tuple(identities)
        self.overrides = self.profile.get('repositories', {})
        if not isinstance(self.overrides, dict):
            raise ValueError('Orca profile repositories must be an object')
        if self.profile.get('deploy', False) is not False or self.profile.get('allow_push', False) is not False:
            raise ValueError('Orca pilot can only integrate locally; push and deployment must be disabled')

        self.protected = set(self.workspaces.values()) | set(workspace_paths(
            self.formal, FORMAL_PROJECT_CONFIG).values()) | {ROOT / '.local/zentao-delivery-v2'}
        formal_db = os.getenv('ZENTAO_DELIVERY_DATABASE')
        if formal_db:
            self.protected.add(Path(formal_db).expanduser().resolve().parent)
        for config, config_file in ((self.config, self.config_path), (self.formal, FORMAL_PROJECT_CONFIG)):
            self.protected.update((config_file.parent / value['source_path']).resolve()
                                  for value in config.get('backend_dependencies', {}).values()
                                  if value.get('source_path'))
        if any(overlaps(self.state_dir, path) for path in self.protected):
            raise ValueError('Orca state_dir overlaps a formal checkout or ledger')
        self.repositories = dict(self._repositories())
        self.allowed_repo_keys = tuple(self.repositories)
        if set(self.overrides) - set(self.allowed_repo_keys):
            raise ValueError('Orca profile includes repositories outside the configured write scope')

    def _repositories(self):
        development = self.config['development']
        permitted = set(self.config['runtime']['worker_git_write_repositories'])
        for scope, mapping in (('frontend', development['frontend_bundle']['applications']),
                               ('backend', development['backend_bundle']['services'])):
            workspace = self.workspaces[scope]
            for name, value in mapping.items():
                key = f'{scope}:{name}'
                if key in permitted:
                    source = (workspace / value['repository']).resolve()
                    if not source.is_relative_to(workspace):
                        raise ValueError(f'Repository path leaves its configured workspace: {key}')
                    yield key, (source, value)
        for name, value in self.config.get('backend_dependencies', {}).items():
            if value.get('access') == 'writable' and value.get('delivery'):
                yield f'backend:{name}', ((self.config_path.parent / value['source_path']).resolve(),
                                           value['delivery'])

    def repo(self, key):
        if key not in self.repositories:
            raise ValueError(f'Repository not writable in project configuration: {key}')
        source, definition = self.repositories[key]
        business_branch = definition['branch']
        override = self.overrides.get(key)
        if override is None:
            path, branch = source, business_branch
        else:
            if not isinstance(override, dict):
                raise ValueError(f'Orca repository override must be an object: {key}')
            path = absolute_path(override.get('path'), f'Orca repository path ({key})')
            if any(overlaps(path, protected) for protected in self.protected):
                raise ValueError(f'Orca repository path overlaps a formal checkout or ledger: {key}')
            git_dir = path / '.git'
            if git_dir.is_file() or git_dir.resolve() != git_dir:
                raise ValueError(f'Orca repository path must hold an independent Git clone: {key}')
            branch = override.get('integration_branch', business_branch)
            if not isinstance(branch, str) or not branch.strip():
                raise ValueError(f'Invalid Orca integration branch: {key}')

        scope = key.split(':', 1)[0]
        guides = [self.workspaces[scope] / 'AGENTS.md', path / 'AGENTS.md']
        canonical_guide = source / 'AGENTS.md'
        if path != source and not guides[-1].is_file():
            guides[-1] = canonical_guide
        return {'key': key, 'path': str(path), 'branch': branch, 'business_branch': business_branch,
                'scope': scope, 'guides': list(dict.fromkeys(str(guide) for guide in guides if guide.is_file())),
                'build_command': definition.get('build_command'), 'test_command': definition.get('test_command'),
                'start': definition.get('start'), 'acceptance': definition.get('acceptance')}

    def _candidate(self, session, kind, item_id, formal_project_id):
        zentao = self.config['zentao']
        formal = self.formal['zentao']
        try:
            reply = session._v2('GET', f'/{ITEM_TYPES[kind]}/{item_id}')
        except ZenTaoError as exc:
            if exc.status == 404:
                return None
            raise
        original = reply.get(kind, reply)
        row = normalized(kind, original)
        if row['id'] != item_id:
            raise ValueError('ZenTao returned a different ticket identity')
        if (row['deleted'] or row['assigned_to'] not in self.assignees or
                not row['title'].startswith(self.title_prefix) or
                row['status'] not in zentao['accepted_statuses'].get(kind, [])):
            return None

        source = row['source']
        same_instance = formal['base_url'].rstrip('/') == zentao['base_url'].rstrip('/')
        if kind == 'story' and source['project_id'] is None:
            needs_pilot_membership = not matches_source(zentao, self.project_id, source)
            needs_formal_membership = (same_instance and row['assigned_to'] in formal['assigned_to_accounts']
                                       and not matches_source(formal, formal_project_id, source))
            if needs_formal_membership:
                formal_members = pages(session, f'/projects/{formal_project_id}/stories', 'stories', [])
                if any(object_id(member['id']) == item_id for member in formal_members):
                    return None
            if needs_pilot_membership:
                pilot_members = pages(session, f'/projects/{self.project_id}/stories', 'stories', [])
                if any(object_id(member['id']) == item_id for member in pilot_members):
                    source['project_id'] = self.project_id

        if not matches_source(zentao, self.project_id, source):
            return None
        if same_instance and eligible(formal, formal_project_id, row):
            return None

        fields = ('title', 'spec', 'verify') if kind == 'story' else ('title', 'steps')
        materials = {key: original[key] for key in fields if isinstance(original.get(key), str)}
        files = original.get('files') or []
        if isinstance(files, dict):
            files = files.values()
        materials['files'] = [{'id': str(file['id']), 'title': file['title']} for file in files
                              if isinstance(file, dict) and str(file.get('id', '')).isdecimal()
                              and isinstance(file.get('title'), str)]
        return {'kind': kind, 'item_id': item_id, 'instance': zentao['base_url'], 'project_id': self.project_id,
                'title': row['title'], 'assigned_to': row['assigned_to'], 'status': row['status'],
                'priority': row['priority'], 'source': source, 'materials': materials}

    def _formal_project_id(self, session):
        formal = self.formal['zentao']
        if formal['base_url'].rstrip('/') != self.config['zentao']['base_url'].rstrip('/'):
            return None
        return get_project_id(session, formal['project_name'])

    def list_candidates(self):
        if not self.identities:
            return []
        session = get_remote(self.config).session
        formal_project_id = self._formal_project_id(session)
        candidates = []
        for identity in self.identities:
            kind, item_id = identity.split(':', 1)
            candidate = self._candidate(session, kind, item_id, formal_project_id)
            if candidate is not None:
                candidates.append(candidate)
        return sorted(candidates, key=lambda item: (
            int(item['priority']) if str(item['priority']).isdecimal() else 999, int(item['item_id'])))

    def read_candidate(self, kind, item_id):
        item_id = object_id(item_id)
        if f'{kind}:{item_id}' not in self.identities:
            raise ValueError('Ticket is outside the explicit Orca pilot allowlist')
        session = get_remote(self.config).session
        item = self._candidate(session, kind, item_id, self._formal_project_id(session))
        if item is None:
            raise ValueError('Ticket no longer meets the Orca pilot rules')
        return item

    def writeback(self, item, operation, body, *, send=True):
        if not isinstance(operation, str) or not OPERATION.fullmatch(operation):
            raise ValueError('Invalid ZenTao writeback operation identity')
        if not isinstance(body, str) or f'[{operation}]' not in body:
            raise ValueError('Writeback body is missing its operation identity')
        original = self.read_candidate(item['kind'], item['item_id'])
        remote = OriginalItemRemote(self.config)
        receipt = remote.match(original, operation, 'comment', body, None)
        if receipt is None and send:
            remote.send(original, 'comment', body, None)
            receipt = remote.match(original, operation, 'comment', body, None)
            if receipt is None:
                raise RuntimeError('ZenTao comment write was not verified by readback')
        return receipt
