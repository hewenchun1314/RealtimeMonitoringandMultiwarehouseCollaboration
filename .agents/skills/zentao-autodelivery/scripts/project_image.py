"""Build a pinned image through a project entry and verify its Docker archive."""

from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import tarfile

from project_delivery import COMMIT, WINDOWS_DEVICE

VERSIONS_LABEL = 'io.zentao.versions'
REVISION_LABEL = 'org.opencontainers.image.revision'


def project_tag(repository, entry, platform, versions, *, base=None, dependencies=None, paths=None):
    identity = {'entry': {key: entry.get(key) for key in ('sha', 'script', 'argv', 'executor', 'tools')},
                'platform': platform, 'versions': versions, 'base': base,
                'dependencies': dependencies or {}, 'paths': paths or {}}
    fingerprint = sha256(json.dumps(identity, sort_keys=True, separators=(',', ':')).encode()).hexdigest()[:32]
    return f'{repository}:zt-{fingerprint}'


def relative_parts(name):
    if not isinstance(name, str) or not name or re.search(r'[\\:\x00-\x1f]', name):
        raise ValueError('Expected a safe relative file path')
    path = PurePosixPath(name)
    if (path.is_absolute() or not path.parts or '..' in path.parts
            or any(part.endswith(('.', ' ')) or WINDOWS_DEVICE.fullmatch(part) for part in path.parts)):
        raise ValueError('Expected a safe relative file path')
    return path.parts


def committed_tree(repository, sha, destination, command):
    """Export tracked source without running checkout filters, hooks or project code."""
    if not isinstance(sha, str) or not COMMIT.fullmatch(sha):
        raise ValueError('Build source requires a pinned Git commit')
    repository = Path(repository).resolve(strict=True)
    git = ('git', '-C', str(repository))
    root = Path(command(*git, 'rev-parse', '--show-toplevel').stdout.strip()).resolve()
    if root != repository or command(*git, 'rev-parse', '--verify', sha + '^{commit}').stdout.strip() != sha:
        raise ValueError('Build source must be an exact commit in the selected repository')
    destination.mkdir(parents=True, exist_ok=True)
    if destination.resolve() != destination:
        raise ValueError('Build source may not replace a linked directory')
    archive = destination.with_name(destination.name + '.zt-source.tar')
    if archive.exists():
        raise ValueError('Unexpected source export path')
    try:
        command(*git, 'archive', '--format=tar', '--output=' + str(archive), sha)
        with tarfile.open(archive, 'r:') as tar:
            for member in tar:
                parts = relative_parts(member.name)
                output = destination.joinpath(*parts)
                if output.resolve() != output or (not member.isdir() and not member.isfile()):
                    raise ValueError('Build source contains a linked or unsupported entry')
                if member.isdir():
                    output.mkdir(parents=True, exist_ok=True)
                else:
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with output.open('xb') as stream, tar.extractfile(member) as source:
                        while chunk := source.read(1024 * 1024):
                            stream.write(chunk)
                    output.chmod(0o755 if member.mode & 0o111 else 0o644)
    finally:
        archive.unlink(missing_ok=True)


def archive_digest(archive, image_tag, platform, versions, *, revision=None, verified_output=None):
    with tarfile.open(archive, 'r:') as tar:
        entries = {}
        for member in tar.getmembers():
            name = '/'.join(relative_parts(member.name))
            if name in entries or (not member.isfile() and not member.isdir()):
                raise ValueError('Image archive contains duplicate or unsupported entries')
            entries[name] = member

        def read_file(name, limit):
            file = entries.get('/'.join(relative_parts(name)))
            if not file or not file.isfile() or not 0 < file.size <= limit:
                raise ValueError('Image archive is missing a bounded config or manifest')
            with tar.extractfile(file) as stream:
                return stream.read()

        manifest = json.loads(read_file('manifest.json', 1024 * 1024))
        if (not isinstance(manifest, list) or len(manifest) != 1 or not isinstance(manifest[0], dict)
                or manifest[0].get('RepoTags') != [image_tag]):
            raise ValueError('Image archive must contain exactly the approved tag')
        image = manifest[0]
        layers = image.get('Layers')
        if not isinstance(layers, list):
            raise ValueError('Image archive layer is missing or invalid')
        paths = ['/'.join(relative_parts(layer)) for layer in layers]
        config_path = '/'.join(relative_parts(image.get('Config')))
        if config_path == 'manifest.json' or any(
                name in ('manifest.json', config_path) or name not in entries or not entries[name].isfile()
                for name in paths):
            raise ValueError('Image archive layer is missing or invalid')
        payload = read_file(config_path, 8 * 1024 * 1024)
        config = json.loads(payload)
        execution = config.get('config') if isinstance(config, dict) else None
        labels = execution.get('Labels') if isinstance(execution, dict) else None
        label = labels.get(VERSIONS_LABEL) if isinstance(labels, dict) else None
        if (not isinstance(label, str) or f'{config.get("os")}/{config.get("architecture")}' != platform
                or json.loads(label) != versions
                or revision is not None and labels.get(REVISION_LABEL) != revision):
            raise ValueError('Image archive platform or source versions do not match the request')
        if verified_output is not None:
            # The publisher loads only the verified image. Alternate OCI indexes,
            # legacy repository mappings and extra entries stay in the input file.
            with tarfile.open(verified_output, 'x:') as clean:
                verified = [{'Config': config_path, 'RepoTags': [image_tag], 'Layers': paths}]
                for name, data in (('manifest.json', json.dumps(verified).encode()), (config_path, payload)):
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    clean.addfile(info, BytesIO(data))
                for name in dict.fromkeys(paths):
                    info = tarfile.TarInfo(name)
                    info.size = entries[name].size
                    with tar.extractfile(entries[name]) as layer:
                        clean.addfile(info, layer)
        return 'sha256:' + sha256(payload).hexdigest()


def build_project_archive(entry, data, output, *, timeout, revision=None, evidence_directory=None):
    from project_delivery import execute_entry

    output.mkdir()
    result = execute_entry(entry, {**data, 'output_directory': str(output)}, output,
                           timeout=timeout, evidence_directory=evidence_directory)
    if not isinstance(result, dict) or any(result.get(field) != data[field]
                                          for field in ('attempt_id', 'platform', 'versions')):
        raise ValueError('Image build receipt does not match the active attempt and input versions')
    path = output.joinpath(*relative_parts(result.get('archive')))
    if output.resolve() != output or path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('Image archive must be an ordinary file inside the attempt output directory')
    verified = output.parent / 'verified-image.tar'
    digest = archive_digest(path, data['image_tag'], data['platform'], data['versions'], revision=revision,
                            verified_output=verified)
    return verified, digest


def remaining_build_time(request):
    remaining = (datetime.fromisoformat(request['deadline_at']) - datetime.now(timezone.utc)).total_seconds()
    if remaining <= 0:
        raise ValueError('The image build deadline has elapsed')
    return remaining


def authorize_publish(request, image):
    if 'project_entry' not in request:
        return
    from deploy_control import deployment_action

    authority = request['authority']
    result = deployment_action('authorize_publish', authority['marker'], Path(authority['database']),
                               Path(authority['config_path']), attempt_id=request['attempt_id'], image=image,
                               base_image=request.get('resolved_base_image', request.get('settings', {}).get('base_image')))
    if result['status'] != 'deployment_authorized':
        raise ValueError(result.get('reason') or 'Image publication is no longer authorized')
