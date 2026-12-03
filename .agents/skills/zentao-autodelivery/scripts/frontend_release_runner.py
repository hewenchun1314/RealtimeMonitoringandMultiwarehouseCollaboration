"""Start or reconcile a controlled frontend publication attempt."""

from datetime import datetime
from pathlib import Path
import json
import sys

from backend_deploy_runner import (deployment_action, publication_fields, record_finish, recover_stage,
                                   wait_for_tag_locks)
from frontend_release import project_base, read_overlay_base, tag_for, with_project_base
from ledger import item_directory
from rancher_mcp import RancherMcpError
from stage_runner import run_stage, write_json


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}


def prepare_project_release(request, root):
    if request['settings'].get('base_image_source') == 'deployment':
        # Key the pinned input by the request with its configured probe. It is
        # reused after a stopped attempt even if that attempt updated Rancher.
        key = tag_for(request).rsplit(':', 1)[1]
        path = root / 'inputs' / (key + '.json')
        saved = read_json(path)
        if not saved:
            if 'project_push_entry' in request:
                from project_publication import read_project_baseline
                saved = read_project_baseline(request)
            else:
                saved = read_overlay_base(request)
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json(path, saved)
        request = {**with_project_base(request, saved.get('resolved_base_image')),
                   'expected_previous_image': saved['expected_previous_image']}
        if 'deployment_uid' in saved:
            request['deployment_uid'] = saved['deployment_uid']
    return {**request, 'expected_image_tag': tag_for(request)}


def run_frontend_release(marker, database, config_path, project_root, *, recover=False):
    def action(name, **fields):
        return deployment_action(name, marker, database, config_path, **fields)

    claim = action('claim')
    status = claim['status']
    if status not in ('deployment_claimed', 'deployment_busy') or 'attempt_id' not in claim:
        return claim
    attempt_id = claim['attempt_id']
    deadline = datetime.fromisoformat(claim['deadline_at'])
    root = item_directory(database, marker) / 'frontend-releases'
    attempts = root / 'attempts'
    checkpoint = attempts / attempt_id / 'finish.json'
    request_path = checkpoint.with_name('request.json')
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    phase = 'publish-frontend'

    def finish(result):
        return record_finish(action, checkpoint, deadline, result, timeout_summary='前端镜像发布已到执行截止时间')

    if status == 'deployment_busy':
        if not recover:
            return claim
        saved = read_json(checkpoint)
        if saved:
            if saved.get('attempt_id') != attempt_id or not saved.get('stop_confirmed'):
                return claim
            return finish(saved)
        request = read_json(request_path)
        proof = recover_stage(checkpoint.parent / phase, attempt_id, phase)
    elif claim.get('blocked'):
        return finish({
            'attempt_id': attempt_id, 'outcome': 'skipped', 'summary': claim['blocked'],
            'retryable': False, 'evidence': {}, 'stop_confirmed': True,
            'stop_evidence': {'mechanism': 'no_launch_records'},
        })
    else:
        request = claim['frontend_request']
        if 'project_entry' in request:
            request = {**request, **publication_fields(marker, database, config_path, claim)}
            try:
                request = prepare_project_release(request, root)
                lock = wait_for_tag_locks(action, attempt_id, [request['expected_image_tag']], deadline,
                                          base_image=project_base(request))
            except (OSError, ValueError, TypeError, KeyError, RancherMcpError) as error:
                lock = {'status': 'deployment_revoked', 'reason': str(error)}
            if lock['status'] != 'deployment_tags_locked':
                return finish({
                    'attempt_id': attempt_id,
                    'outcome': 'timed_out' if lock['status'] == 'deadline_elapsed' else 'failed',
                    'summary': lock.get('reason', '无法锁定本单前端镜像'), 'evidence': {},
                    'stop_confirmed': True, 'stop_evidence': {'mechanism': 'no_launch_records'},
                })
        write_json(request_path, request)
        journal = root / (tag_for(request).rsplit(':', 1)[1] + '.json')
        publisher = Path(__file__).with_name('frontend_release.py')
        proof = run_stage(attempt_id, phase, deadline, project_root, attempts, None,
                          [sys.executable, '-B', str(publisher), '--request', str(request_path),
                           '--journal', str(journal)], recoverable=True)

    if (not proof or proof.get('attempt_id') != attempt_id or proof.get('phase') != phase
            or not proof.get('stop_confirmed') or not proof.get('stop_evidence')):
        return {'status': 'deployment_busy', 'attempt_id': attempt_id}
    evidence = read_json(root / (tag_for(request).rsplit(':', 1)[1] + '.json')) if request else {}
    outcome = proof['outcome']
    project_publication = 'project_push_entry' in request
    complete = evidence.get('status') == 'published'
    if project_publication:
        from deploy_state import project_publication_matches
        complete = complete and project_publication_matches(evidence, request.get('project_target'))
    if outcome == 'success' and not complete:
        outcome = 'failed'
    if outcome == 'success':
        registry = '' if project_publication else ' Harbor'
        summary = f'前端镜像已推送{registry} {evidence["image"]}（{evidence["digest"]}）'
        if project_publication and evidence.get('deployment'):
            summary += f'，项目已核对部署目标 {evidence["deployment"]["target_id"]}'
        elif evidence.get('rancher'):
            summary += '，Rancher 已核对模板摘要和就绪 Pod'
    else:
        summary = '前端镜像发布未通过，详见本单发布日志'
    return finish({
        'attempt_id': attempt_id, 'outcome': outcome, 'summary': summary, 'evidence': evidence,
        'stop_confirmed': True, 'stop_evidence': proof['stop_evidence'],
    })
