"""Run project-owned publication with immutable inputs and separate recovery receipts."""

from hashlib import file_digest, sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

from deploy_state import DIGEST, TAG
from project_delivery import execute_entry, relative_file
from project_image import authorize_publish, remaining_build_time
from stage_runner import write_json

RECHECK_SECONDS = 60
PROBE_DELAY_SECONDS = 2


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def operation_payload(entry, target, image, fields):
    kind = entry['kind']
    return {**fields, 'operation': kind, 'target': target, 'image': image,
            'operation_id': fingerprint([kind, target['id'], image])}


def invoke(entry, payload, action, output, timeout):
    with TemporaryDirectory(prefix=f'{action}-', dir=output) as temporary:
        result = execute_entry(entry, {**payload, 'action': action}, Path(temporary), timeout=timeout,
                               evidence_directory=output / 'entry-runs')
    if (not isinstance(result, dict) or result.get('operation_id') != payload['operation_id']
            or result.get('target_id') != payload['target']['id'] or result.get('image') != payload['image']):
        raise ValueError('Project returned a receipt for a different operation, target or image')
    if result.get('state') not in ('absent', 'pending', 'ready'):
        raise ValueError('Project publication result must report absent, pending or ready')
    return result


def observe(request, entry, payload, output):
    result = invoke(entry, payload, 'probe', output, min(90, remaining_build_time(request)))
    end = monotonic() + min(RECHECK_SECONDS, remaining_build_time(request))
    while result['state'] == 'pending' and (wait := end - monotonic()) > PROBE_DELAY_SECONDS:
        sleep(PROBE_DELAY_SECONDS)
        result = invoke(entry, payload, 'probe', output, min(wait - PROBE_DELAY_SECONDS, remaining_build_time(request)))
    return result


def probe_or_apply(request, entry, payload, output, *, archive=None, verified_before=None,
                   previous_write=False, before_apply=None):
    result = observe(request, entry, payload, output)
    if result['state'] == 'absent':
        if verified_before:
            raise ValueError(f'Previously verified {verified_before} is no longer present; reconcile the drift')
        if previous_write:
            raise ValueError('Previous deployment write remains unconfirmed; reconcile without applying the old image')
        authorize_publish(request, request['expected_image_tag'])
        if before_apply:
            before_apply()
        apply = {**payload, 'archive': str(archive), 'source_root': str(archive.parent)} if archive else payload
        invoke(entry, apply, 'apply', output, remaining_build_time(request))
        result = observe(request, entry, payload, output)
    if result['state'] != 'ready':
        raise ValueError('Project publication is still pending; reconcile before retrying')
    return result


def read_journal(path):
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(saved, dict):
        raise ValueError('Project publication journal is invalid')
    return saved


def verified_path(root, archive):
    path = root / relative_file(archive)
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('Verified image archive is outside the project artifact directory')
    return path


def release_artifact(build, root, saved):
    if 'artifact' in saved:
        record = saved['artifact']
        path = verified_path(root, record['path'])
        with path.open('rb') as data:
            if file_digest(data, 'sha256').hexdigest() != record['sha256']:
                raise ValueError('Verified image archive has changed since the build')
        return path, record
    destination = root / ('build-' + uuid4().hex)
    destination.mkdir()
    archive, config_digest = build(destination)
    relative = Path(archive).relative_to(root).as_posix()
    path = verified_path(root, relative)
    if not isinstance(config_digest, str) or not DIGEST.fullmatch(config_digest):
        raise ValueError('Image build returned an invalid config digest')
    with path.open('rb') as data:
        checksum = file_digest(data, 'sha256').hexdigest()
    return path, {'path': relative, 'sha256': checksum, 'config_digest': config_digest}


def run_publication(request, journal, *, image, versions, platform, build, facts=None):
    if not TAG.fullmatch(image) or request.get('expected_image_tag', image) != image:
        raise ValueError('Project publication requires the reserved image tag')
    request = {**request, 'expected_image_tag': image}
    journal = Path(journal).absolute()
    if journal.resolve() != journal:
        raise ValueError('Project publication journal cannot redirect outside its assigned evidence path')
    journal.parent.mkdir(parents=True, exist_ok=True)
    artifacts = journal.with_suffix('.project')
    artifacts.mkdir(exist_ok=True)
    if artifacts.resolve() != artifacts:
        raise ValueError('Project artifact directory cannot be a redirect')
    push = request['project_push_entry']
    deploy = request.get('project_deploy_entry')
    target = request.get('project_target')
    if bool(deploy) != bool(target):
        raise ValueError('Project deployments require both an authorized target and a deploy entry')
    state = read_journal(journal)
    # Bind resumable evidence to the exact approved drivers and release inputs.
    key = fingerprint([image, versions, platform, push, deploy, target])
    if state and state.get('project_release_key') != key:
        raise ValueError('Existing publication journal belongs to a different release')
    state.update({**(facts or {}), 'project_release_key': key, 'image': image, 'versions': versions})
    old_publication = state.get('publication')
    archive = None
    if old_publication:
        config_digest = old_publication['config_digest']
    else:
        archive, artifact = release_artifact(build, artifacts, state)
        config_digest = artifact['config_digest']
        state.update(status='built', artifact=artifact, config_digest=config_digest)
        write_json(journal, state)
    common = {'marker': request['marker'], 'attempt_id': request['attempt_id'], 'platform': platform,
              'versions': versions, 'config_digest': config_digest}
    repository = image.rsplit(':', 1)[0]
    push_target = {'id': repository, 'repository': repository}
    observed = probe_or_apply(request, push, operation_payload(push, push_target, image, common), artifacts,
                              archive=archive, verified_before='registry image' if old_publication else None)
    digest = observed.get('digest')
    platform_digest = observed.get('platform_digest')
    if (not isinstance(digest, str) or not DIGEST.fullmatch(digest) or observed.get('config_digest') != config_digest
            or (platform_digest is not None and (not isinstance(platform_digest, str)
                                                 or not DIGEST.fullmatch(platform_digest)))
            or (old_publication and old_publication['digest'] != digest)):
        raise ValueError('Published image digest does not match the verified build or recorded registry result')
    publication = {'status': 'published', 'image': image, 'digest': digest, 'config_digest': config_digest}
    if platform_digest:
        publication['platform_digest'] = platform_digest
    state.update(status='pushed', digest=digest, config_digest=config_digest, publication=publication)
    write_json(journal, state)
    if deploy:
        immutable = f'{repository}@{digest}'
        payload = operation_payload(deploy, target, immutable,
                                    {**common, 'digest': digest, 'platform_digest': platform_digest,
                                     'expected_previous_image': request.get('expected_previous_image'),
                                     'deployment_uid': request.get('deployment_uid')})

        def record_deployment_write():
            state['deployment_write'] = payload['operation_id']
            write_json(journal, state)

        observed = probe_or_apply(request, deploy, payload, artifacts,
                                  verified_before='deployment' if state.get('deployment') else None,
                                  previous_write='deployment_write' in state, before_apply=record_deployment_write)
        state['deployment'] = deployment_receipt(observed, payload)
        if 'service' in state:
            verification = {'sha': state['sha'], 'image': immutable, 'provider': 'project'}
            if gateway := state['target'].get('gateway_url'):
                verification['url'] = gateway
            state['verification'] = verification
    state['status'] = 'deployed' if 'service' in state and deploy else 'published'
    write_json(journal, state)
    return state


def deployment_receipt(observed, payload):
    evidence = observed.get('evidence')
    if (observed['state'] != 'ready' or observed.get('digest') != payload['digest']
            or not isinstance(evidence, dict) or not evidence):
        raise ValueError('Project deployment did not verify the exact image or return deployment evidence')
    return {'status': 'deployed', 'target_id': payload['target']['id'], 'image': payload['image'],
            'evidence': evidence}


def verify_project_live(entry, target, image, digest, evidence_directory, *, timeout=30, config_digest=None,
                        platform=None, platform_digest=None):
    output = Path(evidence_directory)
    output.mkdir(parents=True, exist_ok=True)
    payload = operation_payload(entry, target, image, {'digest': digest, 'config_digest': config_digest,
                                                        'platform': platform, 'platform_digest': platform_digest})
    return deployment_receipt(invoke(entry, payload, 'probe', output, timeout), payload)


def read_project_baseline(request):
    settings = request['settings']
    entry, target = request['project_deploy_entry'], request['project_target']
    image = settings['base_image']
    payload = operation_payload(entry, target, image,
                                {'attempt_id': request['attempt_id'], 'marker': request['marker'],
                                 'platform': settings['platform']})
    with TemporaryDirectory(prefix='zentao-project-baseline-') as temporary:
        result = invoke(entry, payload, 'baseline', Path(temporary), min(90, remaining_build_time(request)))
    base = result.get('base_image')
    previous = result.get('expected_previous_image')
    repository = settings['image_repository']
    if (result['state'] != 'ready' or not isinstance(base, str) or not base.startswith(repository + '@')
            or not DIGEST.fullmatch(base.split('@', 1)[1]) or not isinstance(previous, str) or not previous):
        raise ValueError('Project baseline probe did not return an immutable authorized image')
    baseline = {'resolved_base_image': base, 'expected_previous_image': previous}
    if isinstance(result.get('deployment_uid'), str) and result['deployment_uid']:
        baseline['deployment_uid'] = result['deployment_uid']
    return baseline
