"""Publish a ZenTao frontend image from the exact, remotely verified merge commits."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from runtime_paths import LOCAL_DIRECTORY
from backend_deploy import DeploymentError, Kubernetes, command, remote_image, required_digest
from deploy_state import COMMIT, LEGACY_FRONTEND_TOOLCHAIN, TAG, frontend_toolchain
from project_image import (authorize_publish, build_project_archive, committed_tree, project_tag,
                           relative_parts, remaining_build_time)
from rancher_mcp import RancherMcpError, current_image, update_and_verify
from stage_runner import write_json


def git(root, *args, allow_failure=False):
    result = command('git', '-c', 'credential.interactive=never', '-c', 'core.longpaths=true', *args, cwd=root,
                     allow_failure=True, timeout=120)
    if result.returncode and not allow_failure:
        raise DeploymentError(f'git {args[0]} failed (exit {result.returncode})')
    return result


def ancestor(root, before, after):
    result = git(root, 'merge-base', '--is-ancestor', before, after, allow_failure=True)
    if result.returncode not in (0, 1):
        raise DeploymentError('Git could not compare the release commits')
    return result.returncode == 0


def remote_tip(root, ref):
    result = git(root, 'ls-remote', '--exit-code', '--heads', 'origin', ref, allow_failure=True)
    if result.returncode == 2:
        return None
    fields = result.stdout.split()
    if result.returncode or len(fields) != 2 or fields[1] != ref or not COMMIT.fullmatch(fields[0]):
        raise DeploymentError('Could not verify the Git remote branch')
    return fields[0]


def read_remote(root, ref):
    for _ in range(3):
        before = remote_tip(root, ref)
        if before is None:
            return None
        fetched = git(root, 'fetch', '--no-tags', '--no-write-fetch-head', '--refmap=', 'origin', ref,
                      allow_failure=True)
        after = remote_tip(root, ref)
        if before == after:
            if fetched.returncode or git(root, 'cat-file', '-t', after).stdout.strip() != 'commit':
                raise DeploymentError('Could not fetch the verified Git remote commit')
            return after
    raise DeploymentError('Git remote branch changed repeatedly during verification')


def synchronize_branch(root, branch, sha, *, allow_push=True):
    ref = f'refs/heads/{branch}'
    current = git(root, 'rev-parse', '--verify', ref).stdout.strip()
    if not COMMIT.fullmatch(sha) or not ancestor(root, sha, current):
        raise DeploymentError('The local target does not contain the admitted merge SHA')
    fetch_urls = git(root, 'remote', 'get-url', '--all', 'origin').stdout.splitlines()
    push_urls = git(root, 'remote', 'get-url', '--push', '--all', 'origin').stdout.splitlines()
    if len(fetch_urls) != 1 or fetch_urls != push_urls:
        raise DeploymentError('Git origin must have one matching fetch and push endpoint')
    remote = read_remote(root, ref)
    if remote and ancestor(root, sha, remote):
        return remote
    if not allow_push:
        raise DeploymentError('Git remote no longer contains the verified merge SHA')
    if remote and not ancestor(root, remote, sha):
        raise DeploymentError('Git remote has diverged from the admitted merge SHA')
    git(root, 'push', '--no-follow-tags', '--recurse-submodules=no', 'origin', f'{sha}:{ref}')
    remote = read_remote(root, ref)
    if not remote or not ancestor(root, sha, remote):
        raise DeploymentError('Git remote did not confirm the pushed merge SHA')
    return remote


def verify_toolchain(request):
    tools = Path(request['release_dir'])
    tooling = frontend_toolchain(request['settings'])
    for name in (tooling['bundle_script'], tooling['patch_script'], tooling['manifest'], tooling['branches']):
        if not (tools / name).is_file():
            raise DeploymentError(f'前端项目打包工具缺少 {name}')
    script = (
        "const m=require('./'+process.argv[2]);"
        "const b=require('./'+process.argv[3])[process.argv[1]];"
        "console.log(JSON.stringify(Object.fromEntries(m.apps.filter(a=>b?.[a.key])"
        ".map(a=>[a.key,{branch:b[a.key],path:a.localDir}]))));"
    )
    mappings = json.loads(command('node', '-e', script, tooling['profile'],
                                  tooling['manifest'], tooling['branches'], cwd=tools, timeout=30).stdout)
    for key, app in request['applications'].items():
        if mappings.get(key) != {'branch': app['branch'], 'path': app['path']}:
            raise DeploymentError(f'{key} 的发布分支或应用目录与打包清单不一致')
        root = Path(app['repository'])
        actual = Path(git(root, 'rev-parse', '--show-toplevel').stdout.strip()).resolve()
        if root != actual:
            raise DeploymentError(f'{key} 不是配置中的独立 Git 仓库')
    command('docker', 'info', '--format', '{{.ServerVersion}}', timeout=30)


def build_archive(request, folder):
    settings = request['settings']
    repo_root = folder / 'source'
    repo_root.mkdir()
    for key, app in sorted(request['applications'].items(), key=lambda pair: pair[1]['path'] != '.'):
        destination = repo_root / app['path']
        if not destination.resolve().is_relative_to(repo_root):
            raise DeploymentError(f'{key} 的工作目录超出发布目录')
        destination.parent.mkdir(parents=True, exist_ok=True)
        git(destination.parent, 'clone', '--no-hardlinks', '--no-checkout', '--config', 'core.longpaths=true', '--',
            app['repository'], str(destination))
        git(destination, 'checkout', '--detach', app['sha'])
        if git(destination, 'rev-parse', 'HEAD').stdout.strip() != app['sha']:
            raise DeploymentError(f'{key} 的发布目录未检出本单版本')
    base = folder / 'base.tar'
    archive = folder / 'frontend.tar'
    command('docker', 'pull', '--platform', settings['platform'], settings['base_image'])
    base_id = required_digest(command('docker', 'image', 'inspect', '--format', '{{.Id}}',
                                      settings['base_image']).stdout.strip())
    command('docker', 'save', '--output', str(base), base_id)
    bundle = Path(request['release_dir'])
    tooling = frontend_toolchain(settings)
    argv = ['node', str(bundle / tooling['bundle_script']), '--env', tooling['profile'],
            '--repo-root', str(repo_root), '--apps', ','.join(sorted(request['applications'])),
            '--non-interactive', '--skip-checkout', '--skip-pull', '--skip-preselect-fetch',
            '--no-cache', '--install', '--no-push', '--image-tar', str(base),
            '--image-tar-out', str(archive), '--out', str(folder / 'bundle')]
    if 'toolchain' in settings:
        argv.extend(['--branches', str(bundle / tooling['branches'])])
        for key, flag in (('manifest', '--manifest'), ('patch_script', '--patch-script')):
            if tooling[key] != LEGACY_FRONTEND_TOOLCHAIN[key]:
                argv.extend([flag, str(bundle / tooling[key])])
    env = {**os.environ, 'npm_config_cache': str(LOCAL_DIRECTORY / 'npm-cache')}
    result = subprocess.run(argv, cwd=bundle, env=env, stdin=subprocess.DEVNULL, check=False)
    if result.returncode:
        raise DeploymentError(f'前端项目打包失败 (exit {result.returncode})')
    return archive


def archive_config(archive):
    with tarfile.open(archive, 'r:') as tar:
        rows = json.load(tar.extractfile('manifest.json'))
        if len(rows) != 1:
            raise DeploymentError('The frontend archive must contain one image')
        config = tar.extractfile(rows[0]['Config']).read()
    return 'sha256:' + sha256(config).hexdigest()


def project_frontend_archive(request, folder, image, evidence):
    source = folder / 'source'
    settings = request['settings']
    applications = {}
    for key, app in sorted(request['applications'].items(), key=lambda pair: pair[1]['path'] != '.'):
        location = source if app['path'] == '.' else source.joinpath(*relative_parts(app['path']))
        committed_tree(app['repository'], app['sha'], location, command)
        applications[key] = {'sha': app['sha'], 'path': app['path']}
    data = {'operation': 'frontend_image', 'marker': request['marker'], 'attempt_id': request['attempt_id'],
            'source_root': str(source), 'platform': settings['platform'], 'image_tag': image,
            'versions': {key: app['sha'] for key, app in applications.items()}, 'applications': applications}
    if base := project_base(request):
        data['base_image'] = base
    return build_project_archive(request['project_entry'], data, folder / 'output',
                                 timeout=remaining_build_time(request), evidence_directory=evidence)


def tag_for(request):
    settings = request['settings']
    versions = {key: app['sha'] for key, app in request['applications'].items()}
    if 'project_entry' in request:
        return project_tag(settings['image_repository'], request['project_entry'], settings['platform'], versions,
                           base=project_base(request),
                           paths={key: app['path'] for key, app in request['applications'].items()})
    source = [request['marker'], settings['base_image'], settings['platform'], versions]
    fingerprint = sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()[:24]
    return f'{settings["image_repository"]}:{fingerprint}-{frontend_toolchain(settings)["profile"]}'


def release_base(settings, saved, kube=None):
    target = settings.get('rancher')
    if not target:
        return settings['base_image'], None
    if saved:
        return saved['base_image'], saved['expected_previous_image']
    before = kube.preflight() if kube else current_image(target, settings['base_image'])
    repo = settings['image_repository']
    name, separator, digest = before.partition('@')
    if not (separator and name == repo) and not (TAG.fullmatch(name) and name.rsplit(':', 1)[0] == repo):
        raise DeploymentError('Rancher 当前前端镜像不属于配置的 Harbor 仓库')
    if separator:
        required_digest(digest)
    current = remote_image(before, settings['platform'])
    if not current:
        raise DeploymentError('Harbor 中找不到 Rancher 当前前端镜像')
    return repo + '@' + current['digest'], before


def project_base(request):
    settings = request['settings']
    return request.get('resolved_base_image', settings.get('base_image'))


def with_project_base(request, base):
    settings = request['settings']
    if settings.get('base_image_source') == 'deployment':
        if not isinstance(base, str) or not base.startswith(settings['image_repository'] + '@'):
            raise DeploymentError('Deployment overlay base must be a digest in the approved image repository')
        required_digest(base.partition('@')[2])
        return {**request, 'resolved_base_image': base}
    if base != settings.get('base_image'):
        raise DeploymentError('Image build base differs from the project authorization')
    return request


def read_overlay_base(request):
    settings = request['settings']
    target = settings['rancher']
    kube = Kubernetes(target) if target.get('kube_server') else None
    base, previous = release_base(settings, {}, kube)
    return {'resolved_base_image': base, 'expected_previous_image': previous,
            **({'deployment_uid': kube.uid} if kube else {})}


def publish_through_project(request, journal, versions):
    from project_publication import run_publication

    settings = request['settings']
    image = tag_for(request)
    if request.get('expected_image_tag') != image:
        raise DeploymentError('Project build tag does not match the acquired release lock')
    base = project_base(request)
    with_project_base(request, base)
    if settings.get('base_image_source') == 'deployment' and (
            not request.get('resolved_base_image') or not request.get('expected_previous_image')):
        raise DeploymentError('Deployment overlay requires the pinned prior image and rollout baseline')
    remote_versions = {
        key: synchronize_branch(Path(app['repository']), app['branch'], app['sha'], allow_push=False)
        for key, app in sorted(request['applications'].items())
    }

    def build(folder):
        if settings.get('image_mode') == 'reuse':
            raise DeploymentError('复用模式需要本单已有可核验的镜像构建回执')
        evidence = journal.parent / 'attempts' / request['attempt_id'] / 'project-build' / folder.name
        return project_frontend_archive(request, folder, image, evidence)

    return run_publication(request, journal, image=image, versions=versions, platform=settings['platform'],
                           build=build, facts={'remote_versions': remote_versions, 'base_image': base})


def publish(request, journal):
    settings = request['settings']
    versions = {key: app['sha'] for key, app in request['applications'].items()}
    if 'project_push_entry' in request:
        return publish_through_project(request, journal, versions)
    try:
        saved = json.loads(journal.read_text(encoding='utf-8'))
    except FileNotFoundError:
        saved = {}
    target = settings.get('rancher', {})
    kube = Kubernetes(target) if target.get('kube_server') else None
    project = 'project_entry' in request
    if project:
        image = tag_for(request)
        if request.get('expected_image_tag') != image:
            raise DeploymentError('Project build tag does not match the acquired release lock')
        base_image = project_base(request)
        with_project_base(request, base_image)
        previous_image = saved.get('expected_previous_image', request.get('expected_previous_image'))
        if settings.get('base_image_source') == 'deployment' and (
                not request.get('resolved_base_image') or not previous_image):
            raise DeploymentError('Deployment overlay requires the pinned prior image and rollout baseline')
        authorize_publish(request, image)
        if kube:
            kube.uid = saved.get('deployment_uid', request.get('deployment_uid'))
            current = kube.preflight()
            if not previous_image:
                previous_image = current
        elif target and not previous_image:
            probe = settings['image_repository'] + '@sha256:' + sha256(image.encode()).hexdigest()
            previous_image = current_image(target, probe)
    else:
        if kube and saved:
            kube.uid = saved['deployment_uid']
            kube.preflight()
        base_image, previous_image = release_base(settings, saved, kube)
        settings = {**settings, 'base_image': base_image}
        request = {**request, 'settings': settings}
        image = tag_for(request)
    if saved and (saved.get('image') != image or saved.get('versions') != versions):
        raise DeploymentError('Existing release receipt does not match the requested image or versions')
    expected = saved.get('config_digest')
    result = {'image': image, 'versions': versions, 'remote_versions': {}, 'base_image': base_image}
    if kube:
        result['deployment_uid'] = kube.uid
    if previous_image:
        result['expected_previous_image'] = previous_image
    for key in ('digest', 'mcp_baseline', 'rancher'):
        if key in saved:
            result[key] = saved[key]
    if expected:
        result['config_digest'] = required_digest(expected)
    if not project:
        verify_toolchain(request)
    for key, app in sorted(request['applications'].items()):
        try:
            args = (Path(app['repository']), app['branch'], app['sha'])
            if project or request.get('git_push_verified'):
                result['remote_versions'][key] = synchronize_branch(*args, allow_push=False)
            else:
                result['remote_versions'][key] = synchronize_branch(*args)
        except DeploymentError as error:
            raise DeploymentError(f'{key}: {error}') from error
        write_json(journal, result)
    write_json(journal, result)
    observed = remote_image(image, settings['platform'])
    if observed and (not project or expected is not None) and observed['config_digest'] != expected:
        raise DeploymentError('Harbor tag points to an unverified image')
    if not observed or project and expected is None:
        if settings.get('image_mode', 'build') == 'reuse':
            raise DeploymentError('复用模式需要本单已有可核验的 Harbor 镜像回执')
        with tempfile.TemporaryDirectory(prefix='ztfe-') as directory:
            if project:
                folder = Path(directory).resolve(strict=True)
                evidence = journal.parent / 'attempts' / request['attempt_id'] / 'project-build' / folder.name
                archive, rebuilt = project_frontend_archive(request, folder, image, evidence)
                if expected is not None and expected != rebuilt:
                    raise DeploymentError('Rebuilt image breaks the prior publication identity')
                expected = rebuilt
            else:
                archive = build_archive(request, Path(directory))
                expected = archive_config(archive)
            command('docker', 'load', '--input', str(archive))
            loaded = command('docker', 'image', 'inspect', '--format', '{{.Id}} {{.Os}}/{{.Architecture}}',
                             expected).stdout.split()
            if loaded != [expected, settings['platform']]:
                raise DeploymentError('Loaded frontend image does not match the archive or requested platform')
            command('docker', 'tag', expected, image)
            result['config_digest'] = expected
            write_json(journal, result)
            if project and not observed:
                observed = remote_image(image, settings['platform'])
            if not observed:
                authorize_publish(request, image)
                command('docker', 'push', image)
                observed = remote_image(image, settings['platform'])
    if not observed or observed['config_digest'] != expected:
        raise DeploymentError('Harbor did not confirm the frontend image contents')
    if saved.get('digest', observed['digest']) != observed['digest']:
        raise DeploymentError('Harbor image digest changed since the prior publication attempt')
    result.update(status='published', digest=observed['digest'])
    write_json(journal, result)
    if target := settings.get('rancher'):
        authorize_publish(request, image)
        ref = settings['image_repository'] + '@' + observed['digest']

        def record(**fields):
            result.update(fields)
            write_json(journal, result)

        if kube:
            current = kube.current_image()
            if current != ref:
                kube.update(previous_image, ref)
            elif not saved.get('digest') or previous_image == ref:
                raise DeploymentError('Deployment already uses the candidate without a prior release receipt')
            proof = kube.verify_rollout(ref, {observed['digest'], observed['platform_digest'], expected})
        else:
            proof = update_and_verify(target, ref, result, record)
        record(rancher={'target': target, 'pod_verification': proof})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--journal', type=Path, required=True)
    args = parser.parse_args()
    os.environ.update(GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never')
    try:
        publish(json.loads(args.request.read_text(encoding='utf-8')), args.journal)
    except (DeploymentError, RancherMcpError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError,
            tarfile.TarError) as error:
        print(f'前端镜像发布失败：{error}', flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
