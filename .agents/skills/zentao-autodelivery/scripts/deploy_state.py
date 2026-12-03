"""Project deployment settings and the ledger contract for release receipts."""

import re
from pathlib import Path
from urllib.parse import urlsplit

from project_delivery import uses_project_publication


DEPLOY_STAGE = 'backend.deploy'
FRONTEND_DEPLOY_STAGE = 'frontend.deploy'
DEPLOY_STAGES = (DEPLOY_STAGE, FRONTEND_DEPLOY_STAGE)
GIT_PUSH_STAGES = ('backend.push', 'frontend.push')
WORKER_STAGES = (*DEPLOY_STAGES, *GIT_PUSH_STAGES)
LEGACY_FRONTEND_TOOLCHAIN = {
    'directory': '../customized-release',
    'profile': 'zentao-ai-development',
    'bundle_script': 'bundle-build.cjs',
    'patch_script': 'patch_image_html_dirs.py',
    'manifest': 'aggregation-platform-bundle.manifest.cjs',
    'branches': 'aggregation-platform-branches.cjs',
}
TARGET_FIELDS = {
    'registry': r'[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?',
    'image_repository': r'[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)+',
    'platform': r'linux/(?:amd64|arm64)',
    'cluster_id': r'[a-zA-Z0-9][a-zA-Z0-9_.:-]*',
    'kube_context': r'[A-Za-z0-9][A-Za-z0-9_.:@/-]*',
    'namespace': r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?',
    'deployment': r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',
    'container': r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?',
}
DIGEST = re.compile(r'sha256:[0-9a-f]{64}')
COMMIT = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
TAG = re.compile(r'[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?/[a-z0-9][a-z0-9._/-]*:[a-zA-Z0-9][a-zA-Z0-9_.-]*')
PROJECT_TARGET_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]*(?:/[A-Za-z0-9][A-Za-z0-9_.:-]*)*')


def frontend_release_config(config):
    return config['development'].get('frontend_bundle', {}).get('deployment', {})


def validate_project_target(target, field):
    if (not isinstance(target, dict) or target.keys() - {'id', 'options'}
            or not isinstance(target.get('id'), str) or len(target['id']) > 256
            or not PROJECT_TARGET_ID.fullmatch(target['id'])
            or not isinstance(target.get('options', {}), dict)):
        raise ValueError(f'{field} requires a stable target id and optional project options')


def frontend_toolchain(release):
    return {**LEGACY_FRONTEND_TOOLCHAIN, **release.get('toolchain', {})}


def backend_packaging(service, settings):
    release = settings.get('deployment', {})
    legacy_smart_geo = 'packaging' not in release and service == 'smart-geo'
    return {
        'version_file': 'publish-version.txt',
        'artifact_glob': 'smart-geo-server/target/*.jar' if legacy_smart_geo else 'target/*.jar',
        'dockerfile': 'Dockerfile',
        'required_dependencies': ['tet-common-java'] if legacy_smart_geo else [],
        **release.get('packaging', {}),
    }


def validate_rancher_target(target, field):
    if not isinstance(target, dict):
        raise ValueError(f'{field} must be an object')
    for key in ('cluster_id', 'namespace', 'deployment', 'container'):
        value = target.get(key)
        if not isinstance(value, str) or not re.fullmatch(TARGET_FIELDS[key], value):
            raise ValueError(f'{field}.{key} is invalid')
    if 'kube_server' in target:
        server = target['kube_server']
        url = urlsplit(server) if isinstance(server, str) else None
        if (not url or url.scheme != 'https' or not url.hostname or url.username is not None
                or url.path != '/k8s/clusters/' + target['cluster_id'] or url.query or url.fragment
                or not re.fullmatch(TARGET_FIELDS['kube_context'], target.get('kube_context') or '')
                or 'mcp_url' in target):
            raise ValueError(f'{field} requires a matching HTTPS Rancher cluster URL and context')
        return
    address = target.get('mcp_url')
    url = urlsplit(address) if isinstance(address, str) else None
    if (not url or url.scheme not in ('http', 'https') or not url.hostname
            or url.username is not None or url.path != '/mcp' or url.query or url.fragment):
        raise ValueError(f'{field}.mcp_url must be an HTTP(S) /mcp endpoint')
    env = target.get('mcp_bearer_token_env')
    if env is not None and (url.scheme != 'https' or not isinstance(env, str)
                            or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', env)):
        raise ValueError(f'{field}.mcp_bearer_token_env requires HTTPS and a valid variable name')


def mcp_rollout_matches(proof, image):
    if not isinstance(proof, dict) or proof.get('image') != image:
        return False
    ready, pods, previous = (proof.get(key) for key in ('ready_replicas', 'pods', 'previous_pods'))
    return (type(ready) is int and ready > 0 and isinstance(pods, list) and len(pods) == ready
            and isinstance(previous, list) and all(isinstance(pod, str) and pod for pod in (*pods, *previous))
            and len(set(pods)) == ready and set(pods).isdisjoint(previous))


def rollout_matches(target, proof, image):
    if not target.get('kube_server'):
        return mcp_rollout_matches(proof, image)
    if not isinstance(proof, dict) or proof.get('image') != image:
        return False
    pods, ready = proof.get('pods'), proof.get('ready_replicas')
    return (bool(proof.get('deployment_uid') and proof.get('revision')) and type(ready) is int and ready > 0
            and isinstance(pods, list) and len(pods) == ready and all(isinstance(p, str) and p for p in pods)
            and len(set(pods)) == ready)


def release_verification(receipt):
    target = receipt['target']
    if 'project_release' in target:
        proof = {'sha': receipt['sha'], 'provider': 'project',
                 'image': receipt['image'].rsplit(':', 1)[0] + '@' + receipt['digest']}
        if target.get('gateway_url'):
            proof['url'] = target['gateway_url']
        return proof
    if target.get('kube_server') or target.get('mcp_url'):
        provider = 'rancher_api' if target.get('kube_server') else 'rancher_mcp'
        return {'sha': receipt['sha'], 'url': target['health_url'], 'provider': provider,
                'image': receipt['image'].rsplit(':', 1)[0] + '@' + receipt['digest']}
    return {'sha': receipt['sha'], 'url': target['gateway_url'].rstrip('/') + target['verification_path']}


def validate_frontend_release(config):
    release = frontend_release_config(config)
    if not isinstance(release, dict) or type(release.get('enabled', False)) is not bool:
        raise ValueError('frontend_bundle.deployment.enabled must be a boolean')
    if not release.get('enabled'):
        return
    if release.get('image_mode', 'build') not in ('build', 'reuse'):
        raise ValueError('frontend_bundle.deployment.image_mode must be build or reuse')
    repository = release.get('image_repository')
    if not isinstance(repository, str) or not TAG.fullmatch(repository + ':check'):
        raise ValueError('frontend_bundle.deployment.image_repository is invalid')
    if release.get('platform') not in ('linux/amd64', 'linux/arm64'):
        raise ValueError('frontend_bundle.deployment.platform is invalid')
    project_publication = uses_project_publication(config)
    if 'rancher' in release and not project_publication:
        validate_rancher_target(release['rancher'], 'frontend_bundle.deployment.rancher')
    if project_publication and 'project_release' in release:
        validate_project_target(release['project_release'], 'frontend_bundle.deployment.project_release')
    elif project_publication and release.get('rancher'):
        raise ValueError('frontend_bundle.deployment.project_release must declare the project deployment target')
    from project_delivery import uses_project_delivery

    project_mode = uses_project_delivery(config)
    base = release.get('base_image')
    if ((base is not None or not project_mode)
            and (not isinstance(base, str) or not base.startswith(repository + '@')
                 or not DIGEST.fullmatch(base.partition('@')[2]))):
        raise ValueError('frontend_bundle.deployment.base_image must pin the repository digest')
    base_source = release.get('base_image_source', 'configured')
    overlay_target = release.get('project_release' if project_publication else 'rancher')
    if (base_source not in ('configured', 'deployment')
            or base_source == 'deployment' and (not overlay_target or not base)):
        raise ValueError('frontend_bundle.deployment.base_image_source requires an authorized deployment and pinned probe')
    if project_mode and 'toolchain' not in release:
        return
    tooling = release.get('toolchain', {})
    if not isinstance(tooling, dict) or ('toolchain' in release and tooling.keys() != LEGACY_FRONTEND_TOOLCHAIN.keys()):
        raise ValueError('frontend_bundle.deployment.toolchain must contain all toolchain settings')
    for key, value in frontend_toolchain(release).items():
        if not isinstance(value, str) or not value.strip() or '\x00' in value:
            raise ValueError(f'frontend_bundle.deployment.toolchain.{key} must be a non-empty string')
        if key == 'directory':
            continue
        pattern = r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}' if key == 'profile' else r'[A-Za-z0-9][A-Za-z0-9._-]*'
        if not re.fullmatch(pattern, value):
            raise ValueError(f'frontend_bundle.deployment.toolchain.{key} is invalid')


def project_services(config):
    return config['development'].get('backend_bundle', {}).get('services', {})


def configured_targets(config):
    targets = {name: release['targets'][release['target']]
               for name, service in project_services(config).items()
               if (release := service.get('deployment')) and release['enabled']}
    if uses_project_publication(config):
        return targets
    return {name: {key: value for key, value in target.items() if key != 'project_release'}
            for name, target in targets.items()}


def validate_configured_targets(config):
    from project_delivery import uses_project_delivery

    project_publication = uses_project_publication(config)
    for service, settings in project_services(config).items():
        if 'deployment' not in settings:
            continue
        release = settings['deployment']
        field = f'{service}.deployment'
        if not isinstance(release, dict) or type(release.get('enabled')) is not bool:
            raise ValueError(f'{field}.enabled must be a boolean')
        targets = release.get('targets', {})
        if not isinstance(targets, dict):
            raise ValueError(f'{field}.targets must be an object')
        if not release['enabled']:
            continue
        dependencies = release.get('build_dependencies', {})
        if not isinstance(dependencies, dict) or any(
                not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', key) or not isinstance(sha, str)
                or not COMMIT.fullmatch(sha) for key, sha in dependencies.items()):
            raise ValueError(f'{field}.build_dependencies must pin module names to Git SHAs')
        if 'packaging' in release or not uses_project_delivery(config):
            validate_backend_packaging(service, settings, field, dependencies)
        selected = release.get('target')
        if not isinstance(selected, str) or selected not in targets:
            raise ValueError(f'{field}.target must name a configured deployment target')
        for name, target in targets.items():
            prefix = f'{field}.targets.{name}'
            if not isinstance(target, dict):
                raise ValueError(f'{prefix} must be an object')
            if project_publication:
                validate_project_target(target.get('project_release'), f'{prefix}.project_release')
                registry, repository, platform = (target.get(key) for key in ('registry', 'image_repository', 'platform'))
                if (not isinstance(registry, str) or not re.fullmatch(TARGET_FIELDS['registry'], registry)
                        or not isinstance(repository, str) or not TAG.fullmatch(f'{registry}/{repository}:check')):
                    raise ValueError(f'{prefix} requires an OCI image repository')
                if not isinstance(platform, str) or not re.fullmatch(TARGET_FIELDS['platform'], platform):
                    raise ValueError(f'{prefix}.platform is invalid')
                if 'gateway_url' in target:
                    validate_gateway(target.get('gateway_url'), prefix)
                continue
            use_mcp = 'mcp_url' in target
            for key, pattern in TARGET_FIELDS.items():
                if use_mcp and key == 'kube_context':
                    continue
                value = target.get(key)
                if not isinstance(value, str) or not re.fullmatch(pattern, value):
                    raise ValueError(f'{prefix}.{key} is invalid')
            url = validate_gateway(target.get('gateway_url'), prefix)
            if use_mcp or 'kube_server' in target:
                validate_rancher_target(target, prefix)
                health = target.get('health_url')
                probe = urlsplit(health) if isinstance(health, str) else None
                if (not probe or probe.scheme not in ('http', 'https') or not probe.hostname
                        or probe.username is not None or not probe.path or probe.path == '/'
                        or probe.query or probe.fragment):
                    raise ValueError(f'{prefix}.health_url must be an HTTP(S) health endpoint')
                continue
            path = target.get('verification_path')
            if not isinstance(path, str) or not re.fullmatch(r'/[A-Za-z0-9._~/-]+', path) or '//' in path:
                raise ValueError(f'{prefix}.verification_path must be a local absolute URL path')
            for key in ('version_field', 'http_credential_ref', 'http_username'):
                if key in target and (not isinstance(target[key], str) or not target[key].strip()):
                    raise ValueError(f'{prefix}.{key} must be a non-empty string')
            if target.get('http_credential_ref') and (url.scheme != 'https' or not target.get('http_username')):
                raise ValueError(f'{prefix} requires HTTPS and http_username to use HTTP credentials')


def validate_gateway(gateway, field):
    url = urlsplit(gateway) if isinstance(gateway, str) else None
    if (not url or url.scheme not in ('http', 'https') or not url.hostname or url.username is not None
            or url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError(f'{field}.gateway_url must be an HTTP origin')
    return url


def validate_backend_packaging(service, settings, field, dependencies):
    packaging = settings['deployment'].get('packaging', {})
    if not isinstance(packaging, dict) or packaging.keys() - {
            'version_file', 'version_key', 'artifact_glob', 'dockerfile', 'required_dependencies'}:
        raise ValueError(f'{field}.packaging must contain supported settings')
    packaging = backend_packaging(service, settings)
    for key in ('version_file', 'artifact_glob', 'dockerfile'):
        value = packaging[key]
        if (not isinstance(value, str) or not value.strip() or '\x00' in value
                or Path(value).is_absolute() or '..' in Path(value).parts):
            raise ValueError(f'{field}.packaging.{key} must stay within the checkout')
    if 'version_key' in packaging and (not isinstance(packaging['version_key'], str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', packaging['version_key'])):
        raise ValueError(f'{field}.packaging.version_key is invalid')
    required = packaging['required_dependencies']
    if not isinstance(required, list) or any(not isinstance(key, str) or key not in dependencies for key in required):
        raise ValueError(f'{field}.build_dependencies must pin all required packaging modules')


def target_key(target):
    if 'project_release' in target:
        return target['project_release']['id']
    return '/'.join(target[key] for key in ('cluster_id', 'namespace', 'deployment'))


def project_publication_matches(receipt, project_target):
    image, digest, config_digest = (receipt.get(field) for field in ('image', 'digest', 'config_digest'))
    if (not isinstance(image, str) or not TAG.fullmatch(image)
            or not all(isinstance(value, str) and DIGEST.fullmatch(value) for value in (digest, config_digest))):
        return False
    publication = receipt.get('publication')
    if (not isinstance(publication, dict) or publication.get('status') != 'published'
            or publication.get('image') != image or publication.get('digest') != digest
            or publication.get('config_digest') != config_digest):
        return False
    deployment = receipt.get('deployment')
    if project_target is None:
        return deployment is None
    return (isinstance(deployment, dict) and deployment.get('status') == 'deployed'
            and deployment.get('target_id') == project_target['id']
            and deployment.get('image') == image.rsplit(':', 1)[0] + '@' + digest
            and isinstance(deployment.get('evidence'), dict) and bool(deployment['evidence']))


def deployed_receipt_matches(receipt, service, sha, target):
    if not isinstance(receipt, dict) or not isinstance(sha, str) or not COMMIT.fullmatch(sha):
        return False
    digest = receipt.get('digest')
    image = receipt.get('image')
    probe = receipt.get('verification')
    common = (receipt.get('status') == 'deployed' and receipt.get('service') == service
            and receipt.get('sha') == sha and receipt.get('target') == target
            and isinstance(digest, str) and DIGEST.fullmatch(digest) is not None
            and isinstance(image, str) and TAG.fullmatch(image) is not None
            and image.rsplit(':', 1)[0] == f'{target["registry"]}/{target["image_repository"]}'
            and isinstance(probe, dict) and probe.get('sha') == sha)
    if 'project_release' in target:
        return bool(common and project_publication_matches(receipt, target['project_release'])
                    and probe == release_verification(receipt))
    if not common or not (target.get('mcp_url') or target.get('kube_server')):
        return common
    expected = release_verification(receipt)
    return probe == expected and rollout_matches(target, receipt.get('pod_verification'), expected['image'])


def release_locks(store, item, *, tags_only=False):
    where = " AND scope='tag'" if tags_only else " AND scope!='frontend-delivery'"
    store.conn.execute('DELETE FROM deployment_locks WHERE item_seq=?' + where, (item['seq'],))
