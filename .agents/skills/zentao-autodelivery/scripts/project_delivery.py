"""Resolve project delivery entries from explicitly authorized Git commits."""

from datetime import timedelta
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4


RELEASE_EXECUTORS = {'frontend_image_push': 'project_publish_executor', 'backend_image_push': 'project_publish_executor',
                     'frontend_deploy': 'project_deploy_executor', 'backend_deploy': 'project_deploy_executor'}
ENTRY_KINDS = {'frontend_e2e', 'frontend_image', 'backend_image'} | RELEASE_EXECUTORS.keys()
ENTRY_BLOCK = re.compile(r'(?m)^```zentao-delivery[ \t]*\r?\n([\s\S]*?)^```[ \t]*(?:\r?$)')
COMMIT = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
FILE_DIGEST = re.compile(r'[0-9a-f]{64}')
OWNER_ID = re.compile(r'(?:frontend|backend):[A-Za-z0-9][A-Za-z0-9_.-]*')
TOOL_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]*')
WINDOWS_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])(?:\..*)?', re.I)
RUNTIME_SUFFIXES = {'node': {'.js', '.mjs', '.cjs'}, 'python': {'.py'}}
GIT_TIMEOUT = 90


def uses_project_delivery(config):
    return config.get('runtime', {}).get('project_delivery_mode') == 'agents_v1'


def uses_project_publication(config):
    return config.get('runtime', {}).get('project_release_mode') == 'project'


def executor_command(runtime, field):
    command = runtime.get(field)
    if (not isinstance(command, list) or not command or
            any(not isinstance(arg, str) or not arg.strip() or '\x00' in arg for arg in command)
            or not Path(command[0]).is_absolute()):
        raise ValueError(f'runtime.{field} must name an absolute isolated launcher command')
    return command


def relative_file(value):
    if not isinstance(value, str) or not value or re.search(r'[\\:\x00-\x1f]', value):
        raise ValueError('Project delivery path must be repository-relative')
    path = PurePosixPath(value)
    if (path.is_absolute() or path.as_posix() != value or not path.parts or
            any(part in ('.', '..') or part.endswith((' ', '.')) or WINDOWS_DEVICE.fullmatch(part)
                for part in path.parts)):
        raise ValueError('Project delivery path must be repository-relative')
    return path


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate project delivery key: {key}')
        result[key] = value
    return result


def parse_entry(document, kind):
    blocks = ENTRY_BLOCK.findall(document)
    if len(blocks) != 1 or kind not in ENTRY_KINDS:
        raise ValueError(f'AGENTS.md must contain one zentao-delivery block for {kind}')
    entries = json.loads(blocks[0], object_pairs_hook=unique_object)
    if not isinstance(entries, dict) or entries.keys() - ENTRY_KINDS:
        raise ValueError('Unknown project delivery entry in AGENTS.md')
    argv = entries.get(kind)
    if (not isinstance(argv, list) or len(argv) != 2 or not isinstance(argv[0], str)
            or argv[0] not in RUNTIME_SUFFIXES):
        raise ValueError(f'AGENTS.md must declare {kind} as [node|python, repository-relative script]')
    script = relative_file(argv[1])
    if script.suffix not in RUNTIME_SUFFIXES[argv[0]]:
        raise ValueError(f'Unexpected project delivery script extension for {kind}')
    return argv


def validate_project_delivery(config):
    runtime = config.get('runtime', {})
    mode = runtime.get('project_delivery_mode', 'legacy')
    if mode not in ('legacy', 'agents_v1'):
        raise ValueError('runtime.project_delivery_mode must be legacy or agents_v1')
    release = runtime.get('project_release_mode', 'legacy')
    if release not in ('legacy', 'project') or (release == 'project' and mode != 'agents_v1'):
        raise ValueError('runtime.project_release_mode project requires agents_v1 delivery')
    if release == 'project' or 'project_publish_executor' in runtime:
        executor_command(runtime, 'project_publish_executor')
    if 'project_deploy_executor' in runtime:
        executor_command(runtime, 'project_deploy_executor')
    if mode == 'legacy' and 'project_delivery_executor' not in runtime:
        return
    executor_command(runtime, 'project_delivery_executor')
    sources = runtime.get('project_delivery_sources')
    if (not isinstance(sources, dict) or (mode == 'agents_v1' and not sources) or any(
            not isinstance(owner, str) or not OWNER_ID.fullmatch(owner) or not isinstance(sha, str)
            or not COMMIT.fullmatch(sha) for owner, sha in sources.items())):
        raise ValueError('runtime.project_delivery_sources must map authorized repositories to exact Git commits')
    coordinator = runtime.get('project_delivery_frontend')
    if coordinator is not None and (not isinstance(coordinator, str) or 'frontend:' + coordinator not in sources):
        raise ValueError('runtime.project_delivery_frontend must name an authorized frontend repository')
    tools = runtime.get('project_delivery_tools', {})
    if not isinstance(tools, dict) or tools.keys() - sources.keys():
        raise ValueError('runtime.project_delivery_tools must name authorized project repositories')
    for owner_tools in tools.values():
        if not isinstance(owner_tools, dict):
            raise ValueError('Project delivery tools must be an object')
        for name, tool in owner_tools.items():
            if (not isinstance(name, str) or not TOOL_NAME.fullmatch(name) or not isinstance(tool, dict)
                    or set(tool) != {'directory', 'files'} or not isinstance(tool['directory'], str)
                    or not tool['directory'].strip() or '\x00' in tool['directory']
                    or not isinstance(tool['files'], dict) or not tool['files']):
                raise ValueError('A project delivery tool requires a directory and pinned files')
            for filename, digest in tool['files'].items():
                relative_file(filename)
                if not isinstance(digest, str) or not FILE_DIGEST.fullmatch(digest):
                    raise ValueError('Project delivery tool files require SHA-256 digests')


def git(repository, *args):
    result = subprocess.run(['git', '-C', str(repository), *args], stdin=subprocess.DEVNULL,
                            capture_output=True, check=False, timeout=GIT_TIMEOUT)
    if result.returncode:
        raise ValueError(f'Cannot verify project delivery files in {repository}')
    return result.stdout


def project_repository(config, config_directory, side, key):
    development = config.get('development', {})
    if side == 'frontend':
        repositories = development.get('frontend_bundle', {}).get('applications', {})
    else:
        repositories = development.get('backend_bundle', {}).get('services', {})
    settings = repositories.get(key)
    workspace = config.get('workspaces', {}).get(side)
    if not isinstance(settings, dict) or not isinstance(settings.get('repository'), str) or not workspace:
        raise ValueError(f'No registered Git repository for {side}:{key}')
    root = (config_directory / workspace).resolve()
    repository = (root / settings['repository']).resolve()
    if not repository.is_relative_to(root):
        raise ValueError('Project delivery repository escapes its workspace')
    return repository, settings.get('branch')


def resolve_entry(admitted, current, config_directory, kind, keys=()):
    if not uses_project_delivery(admitted) or kind not in ENTRY_KINDS:
        raise ValueError('No project delivery entry is active')
    if kind in RELEASE_EXECUTORS and not uses_project_publication(admitted):
        raise ValueError('No project publication entry is active')
    validate_project_delivery(admitted)
    validate_project_delivery(current)
    config_directory = Path(config_directory).resolve()
    runtime, live = admitted['runtime'], current.get('runtime', {})
    frontend = kind.startswith('frontend_')
    side = 'frontend' if frontend else 'backend'
    selected = list(dict.fromkeys(keys))
    coordinator = runtime.get('project_delivery_frontend') if frontend else None
    if coordinator:
        if live.get('project_delivery_frontend') != coordinator:
            raise ValueError('Project delivery coordinator authorization changed')
        key = coordinator
    else:
        if not selected and frontend:
            selected = list(admitted['development'].get('frontend_bundle', {}).get('applications', {}))
        if len(selected) != 1:
            raise ValueError(f'{kind} requires one selected repository or a registered frontend coordinator')
        key = selected[0]
    owner = f'{side}:{key}'
    sha = runtime['project_delivery_sources'].get(owner)
    command_field = RELEASE_EXECUTORS.get(kind, 'project_delivery_executor')
    executor = executor_command(runtime, command_field)
    tools = runtime.get('project_delivery_tools', {}).get(owner, {})
    if (not sha or sha != live.get('project_delivery_sources', {}).get(owner) or
            executor != live.get(command_field) or tools != live.get('project_delivery_tools', {}).get(owner, {})):
        raise ValueError(f'Project delivery authorization changed for {owner}')
    repository, branch = project_repository(admitted, config_directory, side, key)
    if (repository, branch) != project_repository(current, config_directory, side, key):
        raise ValueError(f'Project delivery repository authorization changed for {owner}')
    if (Path(git(repository, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != repository
            or git(repository, 'cat-file', '-t', sha).strip() != b'commit'):
        raise ValueError(f'Project delivery source is not a registered Git commit for {owner}')
    protect_regular_blob(repository, sha, 'AGENTS.md')
    document = git(repository, 'show', f'{sha}:AGENTS.md').decode('utf-8-sig')
    argv = parse_entry(document, kind)
    protect_regular_blob(repository, sha, argv[1])
    return {'owner': owner, 'kind': kind, 'repository': str(repository), 'sha': sha, 'script': argv[1],
            'interpreter': argv[0], 'argv': argv, 'executor': executor,
            'tools': {name: {**tool, 'directory': str((config_directory / tool['directory']).resolve())}
                      for name, tool in tools.items()}}


def protect_regular_blob(repository, sha, filename):
    record = git(repository, 'ls-tree', '-z', sha, '--', filename)
    if not record.startswith((b'100644 blob ', b'100755 blob ')):
        raise ValueError(f'Project delivery requires a tracked regular file: {filename}')


def stage_files(entry, directory):
    root = directory / 'revision'
    root.mkdir()
    archive = directory / 'revision.tar'
    git(entry['repository'], 'archive', '--format=tar', f'--output={archive}', entry['sha'])
    with tarfile.open(archive) as source:
        for member in source:
            if not member.isfile():
                continue
            path = root / relative_file(member.name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as contents, path.open('xb') as output:
                shutil.copyfileobj(contents, output)
    paths = {}
    for name, tool in entry.get('tools', {}).items():
        origin = Path(tool['directory']).resolve(strict=True)
        staged = directory / 'tools' / name
        for filename, expected in tool['files'].items():
            source = (origin / filename).resolve(strict=True)
            if not source.is_relative_to(origin) or not source.is_file():
                raise ValueError(f'Project delivery tool file escapes its directory: {name}/{filename}')
            data = source.read_bytes()
            if sha256(data).hexdigest() != expected:
                raise ValueError(f'Project delivery tool digest changed: {name}/{filename}')
            target = staged / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        paths[name] = str(staged)
    return root, paths


def execute_entry(entry, request, output_directory, *, timeout, evidence_directory=None):
    from stage_runner import run_stage, utc_now

    if timeout <= 0:
        raise ValueError('Project delivery deadline elapsed')
    deadline = utc_now() + timedelta(seconds=timeout)
    output_directory = Path(output_directory).resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    launch_id = uuid4().hex
    result_path = output_directory / f'project-result-{launch_id}.json'
    marker = request.get('marker')
    identity = [entry['repository'], entry['owner'], marker, request.get('operation')]
    execution_key = sha256(json.dumps(identity).encode()).hexdigest()[:32] if marker else uuid4().hex
    with TemporaryDirectory(prefix='zentao-project-entry-') as temp:
        directory = Path(temp).resolve()
        root, tools = stage_files(entry, directory)
        script = root / relative_file(entry['script'])
        input_path = directory / 'request.json'
        input_path.write_text(json.dumps({**request, 'tool_roots': tools}, ensure_ascii=False), encoding='utf-8')
        manifest = directory / 'launch.json'
        command = [entry['interpreter'], str(script), '--request', str(input_path), '--result', str(result_path)]
        manifest.write_text(json.dumps({
            'version': 1, 'operation': request.get('operation'), 'argv': command, 'cwd': str(root),
            'deadline_at': deadline.isoformat(), 'execution_key': execution_key,
            'dispatch_root': str(directory), 'input': str(input_path), 'output': str(output_directory),
            'source_root': request.get('source_root'),
            'authorization': ({field: request[field] for field in ('action', 'target', 'operation_id', 'image')}
                              if request.get('operation') in RELEASE_EXECUTORS else None),
        }, ensure_ascii=False), encoding='utf-8')
        environment = {key: value for key, value in os.environ.items()
                       if key.upper() in {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'LANG', 'LC_ALL'}}
        home = directory / 'home'
        home.mkdir()
        environment.update(HOME=str(home), USERPROFILE=str(home), DOCKER_CONFIG=str(home / '.docker'),
                           TMP=str(directory), TEMP=str(directory), TMPDIR=str(directory),
                           npm_config_cache=str(home / '.npm'))
        result = run_stage('executor', 'project-entry', deadline, root, directory, None,
                           [*entry['executor'], '--request', str(manifest)], agent=False, env=environment)
        evidence = Path(evidence_directory or output_directory).resolve() / f'project-entry-{launch_id}'
        evidence.mkdir(parents=True, exist_ok=False)
        for key in ('stdout_path', 'stderr_path'):
            log = Path(result[key])
            if log.is_file():
                target = evidence / log.name
                shutil.copyfile(log, target)
                result[key] = str(target)
        result_path_local = evidence / 'launcher.json'
        result['receipt_path'] = str(result_path_local)
        result_path_local.write_text(json.dumps({**result, 'execution_key': execution_key,
                                                'project_entry_sha': entry['sha']}, ensure_ascii=False), encoding='utf-8')
        if result['outcome'] != 'success' or result.get('stop_confirmed') is not True:
            raise ValueError(f'Isolated project delivery entry failed: {result["outcome"]}; see {result_path_local}')
        if result_path.is_symlink() or result_path.resolve() != result_path or not result_path.is_file():
            raise ValueError('Isolated project delivery entry did not return a regular result file')
        if result_path.stat().st_size > 1024 * 1024:
            raise ValueError('Project delivery result exceeds 1 MiB')
        value = json.loads(result_path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)
        if not isinstance(value, dict):
            raise ValueError('Project delivery result must be a JSON object')
        return value
