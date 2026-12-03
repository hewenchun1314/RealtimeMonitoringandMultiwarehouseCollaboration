import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / 'scripts'))

from delivery_scope import route_stages
from ledger import encode, transaction, validate_config
from route_execution import v2_repair


def target_config():
    return {'enabled': True, 'target': 'test', 'build_dependencies': {'tet-common-java': 'b' * 40}, 'targets': {'test': {
        'registry': 'registry.example.test:6443', 'image_repository': 'internalrd/smart-geo-srv',
        'platform': 'linux/amd64', 'cluster_id': 'test-cluster', 'kube_context': 'test-kube', 'namespace': 'internalrd',
        'deployment': 'smart-geo-new', 'container': 'smart-geo', 'gateway_url': 'http://example.test:31111/',
        'verification_path': '/tet/smart-geo/actuator/info',
    }}}


class DeployRouteTests(unittest.TestCase):
    def test_only_backend_routes_include_deployment_and_joint_repair_redeploys(self):
        deploy = 'backend.deploy'
        for scope in ('frontend_only', 'backend_only', 'fullstack'):
            self.assertNotIn(deploy, route_stages(scope))
            enabled = route_stages(scope, deploy_enabled=True)
            self.assertEqual(deploy in enabled, scope != 'frontend_only')
            if scope != 'frontend_only':
                self.assertEqual(enabled[enabled.index('backend.integration') + 1], deploy)
        route = {'scope': 'fullstack', 'stages': route_stages('fullstack', deploy_enabled=True)}
        phases = v2_repair('frontend.e2e', {'repair_side': 'backend'}, route)
        self.assertEqual(phases[phases.index('backend.integration') + 1:][:2], [deploy, 'handoff'])

    def test_configuration_rejects_unsigned_target_inputs(self):
        config = json.loads((SKILL.parents[1] / 'zentao-project.json').read_text(encoding='utf-8'))
        service = config['development']['backend_bundle']['services']['smart-geo']
        service['deployment'] = target_config()
        validate_config(config)
        service['deployment']['targets']['test']['deployment'] = '--all-namespaces'
        with self.assertRaisesRegex(ValueError, 'deployment'):
            validate_config(config)

    def test_project_deployment_accepts_non_rancher_target_and_checks_immutable_readback(self):
        from deploy_state import deployed_receipt_matches, target_key, validate_configured_targets

        selected = {'registry': 'registry.example.test', 'image_repository': 'first/web', 'platform': 'linux/amd64',
                    'project_release': {'id': 'github/release/staging', 'options': {'workflow': 'release.yml'}}}
        config = {'runtime': {'project_delivery_mode': 'agents_v1', 'project_release_mode': 'project'},
                  'development': {'backend_bundle': {'services': {'web': {'deployment': {
                      'enabled': True, 'target': 'test', 'targets': {'test': selected}}}}}}}
        validate_configured_targets(config)
        self.assertEqual(target_key(selected), 'github/release/staging')

        sha, digest, config_digest = 'a' * 40, 'sha256:' + 'b' * 64, 'sha256:' + 'c' * 64
        image = 'registry.example.test/first/web:zt-fixture'
        reference = image.rsplit(':', 1)[0] + '@' + digest
        receipt = {'status': 'deployed', 'service': 'web', 'sha': sha, 'target': selected, 'image': image,
                   'digest': digest, 'config_digest': config_digest,
                   'publication': {'status': 'published', 'image': image, 'digest': digest,
                                   'config_digest': config_digest},
                   'deployment': {'status': 'deployed', 'target_id': selected['project_release']['id'],
                                  'image': reference, 'evidence': {'run': 'fixture'}},
                   'verification': {'sha': sha, 'provider': 'project', 'image': reference}}
        self.assertTrue(deployed_receipt_matches(receipt, 'web', sha, selected))
        for bad_deployment in ({**receipt['deployment'], 'target_id': 'wrong'},
                               {**receipt['deployment'], 'image': image},
                               {**receipt['deployment'], 'evidence': {}}):
            self.assertFalse(deployed_receipt_matches({**receipt, 'deployment': bad_deployment}, 'web', sha, selected))

    def test_project_frontend_can_deploy_without_rancher_and_only_neutral_target(self):
        from deploy_state import validate_frontend_release

        deployment = {'enabled': True, 'image_repository': 'registry.example.test/first/web',
                      'platform': 'linux/amd64', 'project_release': {'id': 'first/staging'}}
        config = {'runtime': {'project_delivery_mode': 'agents_v1', 'project_release_mode': 'project'},
                  'development': {'frontend_bundle': {'deployment': deployment}}}
        validate_frontend_release(config)
        deployment['project_release'] = {'id': '../not-a-lock'}
        with self.assertRaisesRegex(ValueError, 'project_release'):
            validate_frontend_release(config)


class DeployWorkerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config_path = self.root / 'project.json'
        self.database = self.root / 'ledger.sqlite3'
        self.config = json.loads((SKILL.parents[1] / 'zentao-project.json').read_text(encoding='utf-8'))
        self.config['development']['backend_bundle']['services']['smart-geo']['deployment'] = target_config()
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        self.sha = 'a' * 40

    def setup_item(self, number, service='smart-geo', accepted=True, scope='backend_only'):
        marker = 'test-marker-' + str(number)
        tasks = {'backend': [], 'frontend': []}
        if scope == 'fullstack':
            tasks = {'backend': [{'id': 'B1'}], 'frontend': [{'id': 'F1', 'depends_on': ['B1']}]}
        route = {'scope': scope, 'source': 'config', 'tasks': tasks,
                 'blockers': [], 'stages': route_stages(scope, deploy_enabled=True)}
        with transaction(self.database) as conn:
            conn.execute("""INSERT INTO work_items(seq,instance,project_id,kind,item_id,title,assigned_to,
                         source_status,eligible,observed_at,state,marker,config_snapshot,chat_id,request_id,stage)
                         VALUES(?, 'fixture', '1','story',?,'task','worker','active',1,'','running',?,?,?,?,
                                'backend.deploy')""",
                         (number, str(number), marker, encode({**self.config, 'workflow_version': 2}),
                          f'chat-{number}', f'request-{number}'))
            conn.execute("INSERT INTO dispatches VALUES(?,?,'desktop','started','')", (f'request-{number}', number))
            stages = [('split', {}, {'route': route}), ('backend.plan', {'services': [service]}, {}),
                      ('backend.code_review', {'versions': {service: self.sha}}, {}),
                      ('backend.integration', {'merged_versions': {service: self.sha}}, {})]
            if accepted:
                stages.insert(3, ('backend.acceptance', {'versions': {service: self.sha}}, {}))
            for stage, evidence, extra in stages:
                result = {'summary': stage, 'evidence': evidence, 'phase': 'verify', 'terminal_step': True, **extra}
                conn.execute("""INSERT INTO attempts(attempt_id,item_seq,run_round,stage,retry_number,
                             started_at,ended_at,outcome,result,phase,phase_started_at)
                             VALUES(?,?,1,?,0,'','','success',?,'verify','')""",
                             (f'{marker}-{stage}', number, stage, encode(result)))
        return marker

    def action(self, operation, marker, **fields):
        from deploy_control import deployment_action

        return deployment_action(operation, marker, self.database, self.config_path, **fields)

    def test_project_build_reserves_exact_tag_and_rechecks_live_authority(self):
        from backend_deploy import image_tag

        self.config['workspaces']['backend'] = '.'
        source = self.root / 'smart-geo'
        source.mkdir()
        git = ['git', '-C', str(source)]
        options = {'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE, 'check': True}
        subprocess.run([*git, 'init'], **options)
        (source / 'AGENTS.md').write_text('```zentao-delivery\n{"backend_image":["python","build.py"]}\n```\n',
                                         encoding='utf-8')
        (source / 'build.py').write_text('# fixture script\n', encoding='utf-8')
        subprocess.run([*git, 'add', '.'], **options)
        subprocess.run([*git, '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-m', 'fixture'], **options)
        sha = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
        self.config['runtime'].update(project_delivery_mode='agents_v1', project_delivery_executor=[sys.executable],
                                      project_delivery_e2e_executor=[sys.executable, 'fixture-e2e'],
                                      project_delivery_sources={'backend:smart-geo': sha})
        marker = self.setup_item(1)
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        claim = self.action('claim', marker)
        self.assertEqual(claim['status'], 'deployment_claimed')
        request = claim['requests']['smart-geo']
        self.assertEqual(request['project_entry']['sha'], sha)
        expected = image_tag(request)
        wrong = expected.rsplit(':', 1)[0] + ':other'
        with self.assertRaisesRegex(ValueError, 'pinned'):
            self.action('lock_tags', marker, attempt_id=claim['attempt_id'], tags=[wrong])
        self.assertEqual(self.action('lock_tags', marker, attempt_id=claim['attempt_id'], tags=[expected])['status'],
                         'deployment_tags_locked')
        self.config['runtime']['project_delivery_mode'] = 'legacy'
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        self.assertEqual(self.action('authorize_publish', marker, attempt_id=claim['attempt_id'], image=expected)['status'],
                         'deployment_authorized')
        self.config['development']['backend_bundle']['services']['smart-geo']['deployment']['enabled'] = False
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        self.assertEqual(self.action('authorize_publish', marker, attempt_id=claim['attempt_id'], image=expected)['status'],
                         'deployment_revoked')

    def test_project_publication_requires_both_entries_and_keeps_target_lock(self):
        from backend_deploy import image_tag

        self.config['runtime'].update(project_delivery_mode='agents_v1', project_release_mode='project',
                                      project_delivery_executor=[sys.executable, 'build'],
                                      project_publish_executor=[sys.executable, 'publish'],
                                      project_deploy_executor=[sys.executable, 'deploy'],
                                      project_delivery_e2e_executor=[sys.executable, 'fixture-e2e'],
                                      project_delivery_sources={'backend:smart-geo': self.sha})
        deployment = self.config['development']['backend_bundle']['services']['smart-geo']['deployment']
        target = {'registry': 'registry.example.test', 'image_repository': 'standalone', 'platform': 'linux/amd64',
                  'project_release': {'id': 'gitops/test', 'options': {'channel': 'staging'}}}
        deployment['targets']['test'] = target
        self.config['development']['frontend_bundle']['deployment']['enabled'] = False
        marker = self.setup_item(1)
        other = self.setup_item(2)
        self.config_path.write_text(encode(self.config), encoding='utf-8')

        def entry(admitted, current, directory, kind, *, keys):
            self.assertEqual(keys, ('smart-geo',))
            return {'kind': kind, 'sha': self.sha}

        with patch('project_delivery.resolve_entry', side_effect=entry):
            claim = self.action('claim', marker)
            request = claim['requests']['smart-geo']
            self.assertEqual(request['project_push_entry']['kind'], 'backend_image_push')
            self.assertEqual(request['project_deploy_entry']['kind'], 'backend_deploy')
            self.assertEqual(request['project_target'], target['project_release'])
            self.assertIsNone(claim['gateway_url'])
            self.assertEqual(self.action('claim', other)['status'], 'deployment_busy')
            image = image_tag(request)
            fields = {'attempt_id': claim['attempt_id']}
            self.assertEqual(self.action('lock_tags', marker, **fields, tags=[image])['status'],
                             'deployment_tags_locked')
            self.assertEqual(self.action('authorize_publish', marker, **fields, image=image)['status'],
                             'deployment_authorized')
            digest, config_digest = 'sha256:' + 'c' * 64, 'sha256:' + 'd' * 64
            immutable = image.rsplit(':', 1)[0] + '@' + digest
            receipt = {'status': 'deployed', 'service': 'smart-geo', 'sha': self.sha, 'target': request['target'],
                       'image': image, 'digest': digest, 'config_digest': config_digest,
                       'publication': {'status': 'published', 'image': image, 'digest': digest,
                                       'config_digest': config_digest},
                       'deployment': {'status': 'deployed', 'target_id': request['project_target']['id'],
                                      'image': immutable, 'evidence': {'health': 'ready'}},
                       'verification': {'sha': self.sha, 'provider': 'project', 'image': immutable}}
            target['project_release']['options']['channel'] = 'newly-selected'
            self.config_path.write_text(encode(self.config), encoding='utf-8')
            self.assertEqual(self.action('authorize_publish', marker, **fields, image=image)['status'],
                             'deployment_revoked')
            self.assertEqual(self.action('finish', marker, **fields, outcome='success', summary='fixture',
                                         evidence={'services': {'smart-geo': receipt}, 'skipped': []})['status'],
                             'attempt_finished')
            with closing(sqlite3.connect(self.database)) as conn:
                self.assertEqual(conn.execute('SELECT outcome FROM attempts WHERE attempt_id=?',
                                             (fields['attempt_id'],)).fetchone()[0], 'failed')

    def test_worker_exclusively_claims_and_locks_same_target(self):
        marker = self.setup_item(1)
        other = self.setup_item(2)
        self.assertEqual(self.action('peek', marker)['status'], 'deployment_pending')
        claim = self.action('claim', marker)
        self.assertEqual(claim.get('status'), 'deployment_claimed', claim)
        self.assertEqual(claim['requests']['smart-geo']['sha'], self.sha)
        self.assertEqual(self.action('claim', marker)['status'], 'deployment_busy')
        self.assertEqual(self.action('claim', other)['status'], 'deployment_busy')
        tag = 'registry.example.test:6443/internalrd/smart-geo-srv:1.0.01'
        result = self.action('lock_tags', marker, attempt_id=claim['attempt_id'], tags=[tag])
        self.assertEqual(result['status'], 'deployment_tags_locked')
        result = self.action('finish', marker, attempt_id=claim['attempt_id'], summary='Release failed',
                             outcome='failed', retryable=False, evidence={'services': {}, 'skipped': []})
        self.assertEqual(result['disposition'], 'close')
        self.assertEqual(self.action('claim', other)['status'], 'deployment_claimed')

    def test_failed_backend_deployment_still_enters_handoff(self):
        self.config['runtime']['split_task_sync'] = False
        marker = self.setup_item(1, scope='fullstack')
        claim = self.action('claim', marker)
        self.assertEqual(claim['status'], 'deployment_claimed', claim)
        result = self.action('finish', marker, attempt_id=claim['attempt_id'], outcome='failed',
                             retryable=False, summary='Release failed',
                             evidence={'services': {}, 'task_blockers': {'B1': 'Release failed'}})
        self.assertEqual((result['disposition'], result['next_stage']), ('next', 'handoff'))

    def test_missing_acceptance_or_revoked_target_blocks_external_writes(self):
        first = self.setup_item(1, accepted=False)
        second = self.setup_item(2)
        claim = self.action('claim', first)
        self.assertTrue(claim.get('blocked'), claim)
        self.assertFalse(claim['requests'])
        self.config['development']['backend_bundle']['services']['smart-geo']['deployment']['enabled'] = False
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        revoked = self.action('claim', second)
        self.assertTrue(revoked.get('blocked'), revoked)
        self.assertFalse(revoked['requests'])

    def test_unconfigured_service_has_explicit_noop(self):
        marker = self.setup_item(1, service='model-python')
        claim = self.action('claim', marker)
        self.assertEqual(claim.get('skipped'), ['model-python'], claim)
        self.assertFalse(claim['requests'])
        self.assertNotIn('blocked', claim)
        with closing(sqlite3.connect(self.database)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM deployment_locks').fetchone()[0], 0)

    def test_independent_targets_cannot_push_the_same_tag_concurrently(self):
        deployment = self.config['development']['backend_bundle']['services']['smart-geo']['deployment']
        deployment['targets']['another'] = {**deployment['targets']['test'], 'deployment': 'other-test'}
        first = self.setup_item(1)
        deployment['target'] = 'another'
        second = self.setup_item(2)
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        one = self.action('claim', first)
        two = self.action('claim', second)
        self.assertEqual([one['status'], two['status']], ['deployment_claimed', 'deployment_claimed'])
        tag = 'registry.example.test:6443/internalrd/smart-geo-srv:1.0.01'
        self.assertEqual(self.action('lock_tags', first, attempt_id=one['attempt_id'], tags=[tag])['status'],
                         'deployment_tags_locked')
        self.assertEqual(self.action('lock_tags', second, attempt_id=two['attempt_id'], tags=[tag])['status'],
                         'deployment_busy')

    def test_kube_context_aliases_share_the_target_lock(self):
        deployment = self.config['development']['backend_bundle']['services']['smart-geo']['deployment']
        deployment['targets']['alias'] = {**deployment['targets']['test'], 'kube_context': 'same-cluster-alias'}
        first = self.setup_item(1)
        deployment['target'] = 'alias'
        second = self.setup_item(2)
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        self.assertEqual(self.action('claim', first)['status'], 'deployment_claimed')
        self.assertEqual(self.action('claim', second)['status'], 'deployment_busy')

    def test_release_runner_advances_real_ledger_and_rejects_chat_claim(self):
        import backend_deploy_runner as runner
        from workflow import run

        marker = self.setup_item(1)
        data = {'action': 'attempt_start', 'event_id': 'chat-claim', 'stage': 'backend.deploy',
                'item': {'instance': 'fixture', 'project_id': '1', 'kind': 'story', 'id': '1'},
                'chat_id': 'chat-1', 'request_id': 'request-1'}
        self.assertEqual(run('record', data, self.config, self.database,
                             config_directory=self.root)['status'], 'deployment_worker_required')
        tag = 'registry.example.test:6443/internalrd/smart-geo-srv:1.0.01'

        def simulate_publisher(*args, **kwargs):
            self.assertTrue(kwargs.get('recoverable'))
            command = args[-1]
            request = json.loads(Path(command[-1]).read_text(encoding='utf-8'))
            self.assertEqual(request['sha'], self.sha)
            target = request['target']
            receipt = {'service': request['service'], 'target': target, 'sha': self.sha,
                       'status': 'deployed', 'image': tag, 'digest': 'sha256:' + 'c' * 64,
                       'pod_verification': {'deployment_uid': 'mock-uid', 'ready_replicas': 1},
                       'verification': {'sha': self.sha, 'url': target['gateway_url'].rstrip('/') +
                                                               target['verification_path']}}
            Path(request['receipt_path']).write_text(encode(receipt), encoding='utf-8')
            return {'outcome': 'success', 'stop_confirmed': True, 'stop_evidence': {'mock': True}}

        with (patch.object(runner, 'image_tag', return_value=tag),
              patch.object(runner, 'run_stage', side_effect=simulate_publisher) as publish):
            result = runner.run_deployment(marker, self.database, self.config_path, self.root)
        publish.assert_called_once()
        self.assertEqual(result['status'], 'attempt_finished', result)
        self.assertEqual(result['disposition'], 'close', result)
        self.assertEqual(self.action('peek', marker)['status'], 'deployment_not_pending')
        with closing(sqlite3.connect(self.database)) as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM deployment_locks').fetchone()[0], 0)
