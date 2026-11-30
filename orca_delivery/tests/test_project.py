import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from orca_delivery import project


class FakeZenTao:
    def __init__(self, *, assignee='', state='active', title='[Orca Pilot] Copy error'):
        self.row = {'id': 23, 'project': 0, 'product': 2, 'assignedTo': assignee,
                    'status': state, 'title': title, 'steps': '<p>Actual, expected</p>'}
        self.calls = []

    def _v2(self, method, path):
        self.calls.append((method, path))
        if path.startswith('/projects?'):
            return {'pager': {'pageID': 1, 'recTotal': 1},
                    'projects': [{'id': 2, 'name': 'Pilot Product'}]}
        if path == '/bugs/23':
            return {'bug': self.row}
        raise AssertionError(path)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        base = Path(self.directory.name)
        self.config = base / 'project' / '.agents' / 'zentao.json'
        self.profile = base / 'isolated' / 'pilot.json'
        self.config.parent.mkdir(parents=True)
        self.profile.parent.mkdir()
        self.app = base / 'project' / 'web' / 'root' / 'sso'
        self.app.mkdir(parents=True)
        (self.app.parents[1] / 'AGENTS.md').write_text('Web instructions', encoding='utf-8')
        (self.app / 'AGENTS.md').write_text('App instructions', encoding='utf-8')
        self.clone = base / 'isolated' / 'sso'
        self.clone.mkdir()
        (self.clone / 'AGENTS.md').write_text('Isolated instructions', encoding='utf-8')
        self.base_settings = {
            'zentao': {'base_url': 'http://example.invalid', 'project_name': 'Pilot Product',
                       'product_id': '2', 'scope_mode': 'project_or_product',
                       'assigned_to_accounts': ['formal'],
                       'accepted_statuses': {'story': ['active'], 'bug': ['active']}},
            'workspaces': {'frontend': '../web', 'backend': '../server', 'requirement': '../req'},
            'runtime': {'worker_git_write_repositories': ['frontend:sso']},
            'development': {'frontend_bundle': {'applications': {
                'sso': {'repository': 'root/sso', 'branch': 'AI-development'}}},
                'backend_bundle': {'services': {}}},
        }
        self.pilot_settings = {
            'state_dir': str(self.profile.parent / 'receipts'),
            'zentao': {'project_id': '2', 'identity_allowlist': ['bug:23'],
                       'assignees': [''], 'title_prefix': '[Orca Pilot]'},
            'repositories': {'frontend:sso': {'path': str(self.clone),
                                              'integration_branch': 'orca-isolated'}},
            'allow_push': False, 'deploy': False,
        }

    def load(self):
        for file, data in ((self.config, self.base_settings), (self.profile, self.pilot_settings)):
            file.write_text(json.dumps(data), encoding='utf-8')
        with patch.object(project, 'FORMAL_PROJECT_CONFIG', self.config):
            return project.Project(self.config, self.profile)

    def test_profile_overrides_only_effective_checkout_and_branch(self):
        config = self.load()
        repo = config.repo('frontend:sso')
        self.assertEqual(Path(repo['path']), self.clone)
        self.assertEqual(repo['business_branch'], 'AI-development')
        self.assertEqual(repo['branch'], 'orca-isolated')
        self.assertEqual(repo['scope'], 'frontend')
        self.assertEqual([Path(path) for path in repo['guides']],
                         [self.app.parents[1] / 'AGENTS.md', self.clone / 'AGENTS.md'])

    def test_pilot_cannot_point_to_protected_checkout(self):
        self.pilot_settings['repositories']['frontend:sso']['path'] = str(self.app)
        with self.assertRaisesRegex(ValueError, 'formal'):
            self.load().repo('frontend:sso')

    def test_a_linked_formal_worktree_is_not_an_isolated_clone(self):
        (self.clone / '.git').write_text(f'gitdir: {self.app / ".git/worktrees/side"}\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'independent Git clone'):
            self.load().repo('frontend:sso')

    def test_pilot_exactly_matches_allowed_id_and_excludes_formal(self):
        config = self.load()
        session = FakeZenTao()
        with patch.object(project, 'get_remote', return_value=SimpleNamespace(session=session)):
            self.assertEqual(config.list_candidates()[0]['materials']['steps'], '<p>Actual, expected</p>')
            self.assertEqual(config.read_candidate('bug', 23)['item_id'], '23')
            with self.assertRaises(ValueError):
                config.read_candidate('bug', 24)
        self.assertNotIn(('GET', '/bugs/24'), session.calls)
        self.pilot_settings['zentao']['assignees'].append('formal')
        config = self.load()
        with patch.object(project, 'get_remote', return_value=SimpleNamespace(session=FakeZenTao(assignee='formal'))):
            self.assertEqual(config.list_candidates(), [])

    def test_writeback_read_only_never_sends(self):
        config = self.load()
        with (patch.object(config, 'read_candidate', return_value={'kind': 'bug', 'item_id': '23',
                                                                  'instance': 'http://example.invalid', 'project_id': '2'}),
              patch.object(project, 'OriginalItemRemote') as factory):
            remote = factory.return_value
            remote.match.return_value = None
            item = {'kind': 'bug', 'item_id': '23'}
            self.assertIsNone(config.writeback(item, 'test', '[test] result', send=False))
            remote.send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
