"""Launch a project entry with a pinned container image and separate build engine."""

import argparse
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit


def sandbox_options(image, operation, network, builder_host):
    if not re.fullmatch(r'(?:[a-z0-9][a-z0-9/_.:-]*@)?sha256:[0-9a-f]{64}', image):
        raise ValueError('Select an immutable project runner image already available on this host')
    options = ['--rm', '--init', '--pull', 'never', '--read-only', '--cap-drop', 'ALL',
               '--security-opt', 'no-new-privileges', '--tmpfs', '/tmp:rw,nosuid,nodev',
               '-e', 'HOME=/tmp', '-e', 'DOCKER_CONFIG=/tmp/.docker']
    if operation not in ('frontend_image', 'backend_image'):
        return [*options, '--network', 'none']
    address = urlsplit(builder_host or '')
    if (network in ('none', 'host', 'bridge', 'default') or not re.fullmatch(r'[A-Za-z0-9_.-]+', network)
            or address.scheme != 'tcp' or not address.hostname or not address.port or address.username is not None
            or address.hostname in ('localhost', '127.0.0.1', '::1', 'host.docker.internal', 'gateway.docker.internal')
            or address.path or address.query or address.fragment):
        raise ValueError('Image entries require a dedicated build engine on an explicitly isolated Docker network')
    return [*options, '--network', network, '-e', f'DOCKER_HOST={builder_host}']


def mount(host, container, *, readonly=True):
    path = Path(host).resolve(strict=True)
    if not path.is_dir() or ',' in str(path):
        raise ValueError('Project launcher mounts require a directory with a Docker-compatible path')
    return ['--mount', f'type=bind,source={path},target={container}'+ (',readonly' if readonly else '')]


def launch(manifest, image, network, builder_host):
    launch_data = json.loads(manifest.read_text(encoding='utf-8'))
    data = json.loads(Path(launch_data['input']).read_text(encoding='utf-8'))
    argv = launch_data['argv']
    root = Path(launch_data['dispatch_root'])
    revision = Path(launch_data['cwd'])
    relative_script = Path(argv[1]).relative_to(revision).as_posix()
    result_name = Path(argv[5]).relative_to(Path(launch_data['output'])).as_posix()
    source = launch_data.get('source_root')
    options = sandbox_options(image, launch_data['operation'], network, builder_host)
    options += mount(revision, '/project/entry')
    options += mount(launch_data['output'], '/project/out', readonly=False)
    if data.get('tool_roots'):
        options += mount(root / 'tools', '/project/tools')
        data['tool_roots'] = {name: f'/project/tools/{name}' for name in data['tool_roots']}
    if source:
        options += mount(source, '/project/source')
        data['source_root'] = '/project/source'
    if data.get('output_directory'):
        data['output_directory'] = '/project/out'
    inputs = root / 'container-input'
    inputs.mkdir()
    (inputs / 'request.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    options += mount(inputs, '/project/in')
    deadline = datetime.fromisoformat(launch_data['deadline_at'])
    remaining = (deadline - datetime.now(timezone.utc)).total_seconds() - 12
    if remaining <= 0:
        raise ValueError('Project entry time budget elapsed before container launch')
    key = launch_data['execution_key']
    if not re.fullmatch(r'[0-9a-f]{32}', key):
        raise ValueError('Invalid project container execution identity')
    name = 'zentao-project-' + key
    label = 'io.zentao.project-execution=' + key
    # An in-container watchdog also bounds the run if the host launcher is interrupted.
    command = ['docker', 'run', *options, '--name', name, '--workdir', '/project/entry',
               '--label', label, '--entrypoint', 'timeout', image, '-k', '3', str(ceil(remaining)),
               argv[0], '/project/entry/' + relative_script,
               '--request', '/project/in/request.json', '--result', '/project/out/' + result_name]
    existing = subprocess.run(['docker', 'container', 'inspect', '--format', '{{.Id}}', name],
                              capture_output=True, text=True, timeout=5, check=False)
    if existing.returncode == 0:
        raise ValueError(f'Project execution container still exists: {name}')
    try:
        subprocess.run(command, stdin=subprocess.DEVNULL, timeout=remaining, check=True)
    finally:
        selector = subprocess.run(['docker', 'ps', '--all', '--filter', 'label=' + label, '--format', '{{.ID}}'],
                                  capture_output=True, text=True, timeout=4, check=True)
        containers = selector.stdout.split()
        if containers:
            subprocess.run(['docker', 'rm', '--force', *containers], capture_output=True, text=True,
                           timeout=5, check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--network', default='none')
    parser.add_argument('--builder-host')
    parser.add_argument('--request', type=Path, required=True)
    args = parser.parse_args()
    launch(args.request, args.image, args.network, args.builder_host)
