import argparse
from datetime import timedelta
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import agentlimb_e2e as e2e
from route_evidence import agentlimb_receipt_error


class PreflightStartupTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(__file__).resolve().parent
        self.config = {
            'workspaces': {'frontend': str(self.workspace)},
            'e2e': {
                'workspace': 'frontend', 'start_command': 'npm run serve-shell-hub',
                'login': {'path': '/login'}, 'platform_entry_path': '/platform',
                'default_work_area': {'name': 'Test area'},
                'agentlimb': {
                    'preflight_origin': 'http://localhost:5000', 'preflight_entry_path': '/data-overview',
                    'preflight_checks': [{'name': 'overview', 'text': '井列表'}],
                    'preflight_startup_ports': [5010],
                },
            },
        }
        self.args = argparse.Namespace(profile=None, scenario=None, marker=None, base_url=None)

    def test_default_browser_check_needs_no_work_item_fixture(self):
        options = e2e.browser_options(self.config, self.args)
        self.assertEqual(options['entryPath'], '/data-overview')
        self.assertEqual(options['checks'], [{'name': 'overview', 'text': '井列表'}])
        self.assertNotIn('credentials', options)

    def test_previous_snapshot_still_uses_agentlimb_without_credentials(self):
        settings = self.config['e2e']
        settings['playwright'] = settings.pop('agentlimb')
        settings['login']['credential_ref'] = 'windows-dpapi:retired'
        options = e2e.browser_options(self.config, self.args)
        self.assertEqual(options['browser'], 'ZenTao-E2E')
        self.assertNotIn('credentials', options)

    def test_receipt_requires_same_candidate_attempt_and_business_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / '.local/zentao-delivery-v2/items/HNF-test/runner.json'
            output.parent.mkdir(parents=True)
            evidence = {'agentlimb_receipt': str(output)}
            versions = {'shell': 'a' * 40}
            receipt = {'runner': 'agentlimb', 'marker': 'HNF-test', 'attempt_id': 'current', 'status': 'failed',
                       'stage': 'acceptance', 'repair_required': True, 'versions': versions,
                       'checks': ['overview'], 'candidate_resources': [{'app': 'shell'}]}

            def check(attempt_id):
                output.write_text(json.dumps(receipt), encoding='utf-8')
                with (patch('route_evidence.stage_evidence', return_value={'versions': versions}),
                      patch('route_evidence.get_split', return_value={})):
                    return agentlimb_receipt_error(None, {'marker': 'HNF-test'}, attempt_id,
                                                 evidence, 'failed', root / '.agents')

            self.assertIsNone(check('current'))
            self.assertIn('active attempt', check('expired'))
            receipt['repair_required'] = False
            self.assertIn('business assertion', check('current'))

    def test_automatic_receipt_needs_current_launch_and_all_apps(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            attempt = 'a' * 32
            output = root / f'.local/zentao-delivery-v2/items/HNF-test/frontend/e2e-{attempt}/agentlimb.json'
            output.parent.mkdir(parents=True)
            item = {'marker': 'HNF-test', 'config_snapshot': json.dumps({'e2e_attestation': 'launch'})}
            versions = {'charts': 'b' * 40}
            receipt = {'runner': 'agentlimb', 'marker': item['marker'], 'attempt_id': attempt, 'status': 'passed',
                       'stage': 'acceptance', 'version_attestation': 'launch', 'versions': versions,
                       'checks': [], 'candidate_resources': [{'app': 'charts', 'url': 'http://localhost:30043/chart.js'}],
                       'host_run': {'stop_confirmed': True, 'stop_evidence': {'owned_processes_active_after_stop': 0}},
                       'scenario_cases': [{'name': 'scenario', 'status': 'passed'}]}

            def check():
                output.write_text(json.dumps(receipt), encoding='utf-8')
                with (patch('route_evidence.frontend_acceptance_versions', return_value=versions),
                      patch('route_evidence.get_split', return_value={'post_merge_e2e': True})):
                    return agentlimb_receipt_error(None, item, attempt, {'agentlimb_receipt': str(output)},
                                                  'passed', root / '.agents')

            self.assertIsNone(check())
            receipt['candidate_resources'][0]['url'] = 'https://example.invalid/chart.js'
            self.assertIn('from its own launch', check())

    def test_optional_profile_uses_its_own_entry_and_assertions(self):
        with tempfile.TemporaryDirectory() as folder:
            self.args.profile = Path(folder) / 'item.json'
            self.args.profile.write_text(json.dumps({'entry_path': '/item', 'checks': []}), encoding='utf-8')
            options = e2e.browser_options(self.config, self.args)
        self.assertEqual(options['entryPath'], '/item')
        self.assertEqual(options['checks'], [])

    def test_open_origin_port_reuses_service_without_starting_another(self):
        options = e2e.browser_options(self.config, self.args)
        with (patch.object(e2e, 'port_in_use', return_value=True), patch.object(e2e, 'port_open', return_value=True),
              patch.object(e2e.subprocess, 'Popen') as start):
            self.assertEqual(e2e.prepare_frontend(self.config['e2e'], options, None), {'mode': 'reused'})
        start.assert_not_called()

    def test_frontend_only_candidate_refuses_to_reuse_the_base_service(self):
        options = e2e.browser_options(self.config, self.args)
        options['startupWorkspace'] = str(self.workspace / 'candidate')
        with patch.object(e2e, 'port_in_use', return_value=True), patch.object(e2e.subprocess, 'Popen') as start:
            self.assertEqual(e2e.prepare_frontend(self.config['e2e'], options, None)['reason'],
                             'candidate-port-in-use')
        start.assert_not_called()

    def test_post_merge_occupied_port_blocks_without_starting_or_stopping_processes(self):
        options = e2e.browser_options(self.config, self.args)
        settings = dict(self.config['e2e'], startup_ports=[5000, 5010, 5080])
        options.update(postMerge=True, startupWorkspace=str(self.workspace))
        with (patch.object(e2e, 'port_in_use', side_effect=lambda host, port: port == 5080),
              patch.object(e2e.subprocess, 'Popen') as start):
            result = e2e.prepare_frontend(settings, options, None)
        self.assertEqual(result, {'mode': 'start-failed', 'reason': 'candidate-port-in-use', 'ports': [5080]})
        start.assert_not_called()

    def test_post_merge_rejects_resource_port_outside_config_without_stopping_anything(self):
        options = e2e.browser_options(self.config, self.args)
        options.update(postMerge=True, startupWorkspace=str(self.workspace),
                       resources=[{'url': 'http://localhost:5011/index.js'}])
        settings = dict(self.config['e2e'], startup_ports=[5000, 5010])
        with self.assertRaisesRegex(ValueError, 'configured startup ports'):
            e2e.prepare_frontend(settings, options, None)

    def test_post_merge_setup_prefers_actual_integration_version_and_main_workspace(self):
        options = e2e.browser_options(self.config, self.args)
        options['resources'] = [{'app': 'shell'}]
        sha = 'a' * 40
        route = {'scope': 'frontend_only', 'post_merge_e2e': True}
        repositories = {'shell': {'source_root': str(self.workspace)}}
        stages = {
            'frontend.branch_check': {'evidence': {'repositories': repositories}},
            'frontend.coding': {'evidence': {'versions': {'shell': 'b' * 40}}},
            'frontend.integration': {'outcome': 'success', 'evidence': {'merged_versions': {'shell': sha}}},
        }
        connection = Mock()
        connection.execute.return_value.fetchone.side_effect = [
            {'seq': 1, 'run_round': 1, 'state': 'running', 'stage': 'frontend.e2e'},
            {'phase': 'verify', 'attempt_id': 'current'},
        ]
        args = argparse.Namespace(marker='HNF-test', candidate_workspace=None, scenario=Path('scenario.json'))
        with (patch.object(e2e.sqlite3, 'connect', return_value=connection),
              patch('deploy_state.configured_targets', return_value={}),
              patch('route_execution.read_history', return_value=(route, stages)),
              patch.object(e2e, 'merged_workspace', return_value={}) as check):
            self.assertEqual(e2e.acceptance_setup(self.config, options, args), {})
        self.assertEqual(options['startupWorkspace'], str(self.workspace))
        self.assertEqual(options['candidateVersions'], {'shell': sha})
        check.assert_called_once_with(options, self.config, repositories, {'shell': sha})

    @unittest.skipUnless(os.name == 'nt', 'Exercises Windows socket reuse')
    def test_windows_startup_ignores_a_stale_connection_probe_on_a_reusable_port(self):
        with tempfile.TemporaryDirectory() as folder, socket.socket() as available:
            available.bind(('127.0.0.1', 0))
            port = available.getsockname()[1]
            available.close()
            options = {'workspace': folder, 'startupWorkspace': folder, 'baseUrl': f'http://127.0.0.1:{port}',
                       'loginPath': '/'}
            settings = {'start_command': ['npm', 'run', 'serve'], 'startup_ports': [port]}
            child = Mock(pid=37, poll=Mock(return_value=None))
            with (patch.object(e2e, 'port_open', return_value=True), patch.object(e2e, 'http_ready', return_value=True),
                  patch.object(e2e, 'launch_frontend', return_value=child) as launch):
                result = e2e.prepare_frontend(settings, options, Path(folder) / 'frontend.log')
            self.assertEqual(result['mode'], 'started')
            launch.assert_called_once()

    def test_next_http_service_reuses_the_same_port_without_stopping_external_listener(self):
        from stage_runner import run_stage, utc_now

        with tempfile.TemporaryDirectory() as folder, socket.socket() as external:
            root = Path(folder)
            external.bind(('127.0.0.1', 0))
            external.listen()
            with socket.socket() as available:
                available.bind(('127.0.0.1', 0))
                port = available.getsockname()[1]
            options = {'workspace': folder, 'startupWorkspace': folder, 'baseUrl': f'http://127.0.0.1:{port}',
                       'loginPath': '/', 'postMerge': True}
            config = {'start_command': [sys.executable, '-m', 'http.server', str(port), '--bind', '127.0.0.1'],
                      'startup_ports': [port, external.getsockname()[1]]}
            conflict = e2e.prepare_frontend(config, options, root / 'frontend.log')
            self.assertEqual(conflict['ports'], [external.getsockname()[1]])
            config['startup_ports'] = [port]
            script = root / 'accept.py'
            script.write_text('import json, sys\nfrom pathlib import Path\n'
                              + f'sys.path.insert(0, {str(Path(e2e.__file__).parent)!r})\n'
                              + 'from agentlimb_e2e import prepare_frontend\n'
                              + f'print(json.dumps(prepare_frontend({config!r}, {options!r}, Path("frontend.log"))))\n',
                              encoding='utf-8')
            for attempt in ('first-item', 'next-item'):
                receipt = run_stage(attempt, 'frontend', utc_now() + timedelta(seconds=20),
                                    root, root / 'runs', None, [sys.executable, '-B', str(script)])
                self.assertEqual(receipt['outcome'], 'success', receipt)
                report = json.loads(Path(receipt['stdout_path']).read_bytes())
                self.assertEqual(report['mode'], 'started', report)
                self.assertTrue(receipt['stop_confirmed'], receipt)
            with socket.create_connection(external.getsockname(), timeout=1):
                pass

    def test_cold_start_waits_for_owned_command_and_required_ports(self):
        options = e2e.browser_options(self.config, self.args)
        child = Mock(pid=37)
        child.poll.return_value = None
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(e2e, 'port_in_use', return_value=False) as excluded,
              patch.object(e2e, 'port_open', side_effect=[True, True]) as port,
              patch.object(e2e, 'http_ready', return_value=True) as ready,
              patch.object(e2e, 'sleep'), patch.object(e2e.subprocess, 'Popen', return_value=child) as start):
            log = Path(folder) / 'frontend.log'
            result = e2e.prepare_frontend(self.config['e2e'], options, log)
        self.assertEqual(result['mode'], 'started')
        self.assertEqual(result['pid'], 37)
        self.assertEqual([call.args[1] for call in excluded.call_args_list], [5000, 5000, 5010])
        self.assertEqual([call.args[1] for call in port.call_args_list], [5000, 5010])
        self.assertEqual(ready.call_args.args, ('http://localhost:5000/login',))
        self.assertEqual(start.call_args.args[0][1:], ['run', 'serve-shell-hub'])
        self.assertEqual(start.call_args.kwargs['cwd'], str(self.workspace))

    def test_scoped_startup_waits_for_the_candidate_http_entry(self):
        options = e2e.browser_options(self.config, self.args)
        options['startupServices'] = [('.', 'serve', 5000), ('.', 'serve', 5006)]
        self.config['e2e']['startup_readiness_paths'] = {'5006': '/cooperation/'}
        child = Mock(pid=37, poll=Mock(return_value=None))
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(e2e, 'port_in_use', return_value=False),
              patch.object(e2e, 'port_open', return_value=True),
              patch.object(e2e, 'http_ready', side_effect=[True, False, True, True]) as ready,
              patch.object(e2e, 'sleep') as pause,
              patch.object(e2e, 'launch_frontend', return_value=child)):
            result = e2e.prepare_frontend(self.config['e2e'], options, Path(folder) / 'frontend.log')
        self.assertEqual(result['mode'], 'started')
        self.assertEqual([call.args[0] for call in ready.call_args_list],
                         ['http://localhost:5000/login', 'http://localhost:5006/cooperation/'] * 2)
        pause.assert_called_once_with(1)

    def test_start_command_exit_is_reported_before_browser(self):
        options = e2e.browser_options(self.config, self.args)
        with (tempfile.TemporaryDirectory() as folder, patch.object(e2e, 'port_in_use', return_value=False),
              patch.object(e2e.subprocess, 'Popen', return_value=Mock(pid=37, poll=Mock(return_value=1)))):
            self.assertEqual(e2e.prepare_frontend(self.config['e2e'], options, Path(folder) / 'frontend.log')['reason'],
                             'start-command-exited')

    def test_deployed_candidate_refuses_reuse_of_unproven_local_service(self):
        options = e2e.browser_options(self.config, self.args)
        options['gatewayUrl'] = 'http://deployment.example.test:31111/'
        with patch.object(e2e, 'port_in_use', return_value=True), patch.object(e2e.subprocess, 'Popen') as start:
            result = e2e.prepare_frontend(self.config['e2e'], options, None)
        self.assertEqual(result['mode'], 'start-failed')
        self.assertEqual(result['reason'], 'candidate-port-in-use')
        start.assert_not_called()

    def test_deployed_candidate_uses_the_recorded_gateway(self):
        self.config['e2e']['start_command'] = 'npm run serve-shell-hub --gateway=http://old.example.test/'
        options = e2e.browser_options(self.config, self.args)
        options['gatewayUrl'] = 'http://deployment.example.test:31111/'
        child = Mock(pid=37, poll=Mock(return_value=None))
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(e2e, 'port_in_use', return_value=False),
              patch.object(e2e, 'port_open', return_value=True),
              patch.object(e2e, 'http_ready', return_value=True),
              patch.object(e2e.subprocess, 'Popen', return_value=child) as start):
            result = e2e.prepare_frontend(self.config['e2e'], options, Path(folder) / 'frontend.log')
        self.assertEqual(result['gateway'], options['gatewayUrl'])
        self.assertEqual(start.call_args.args[0][1:],
                         ["run", "serve-shell-hub", "--gateway=http://deployment.example.test:31111/"])

    def test_wrong_live_backend_blocks_the_browser_before_agentlimb(self):
        options = e2e.browser_options(self.config, self.args)
        target = {'gateway_url': 'http://deployment.example.test:31111/', 'verification_path': '/version'}
        options['gatewayUrl'] = target['gateway_url']
        deployment = {'smart-geo': {'sha': 'a' * 40, 'target': target}}
        args = argparse.Namespace(startup_log=Path('frontend.log'), scenario=Path('scenario.cjs'))
        ordered = Mock()
        ordered.start.return_value = {'mode': 'started'}
        ordered.verify.side_effect = ValueError('live SHA changed')
        with (patch.object(e2e, 'prepare_frontend', ordered.start),
              patch.object(e2e, 'verify_deployment', ordered.verify),
              patch.object(e2e.subprocess, 'run') as browser):
            result = e2e.run_browser(self.config, options, args, deployment=deployment)
        self.assertEqual(result['stage'], 'backend-deployment')
        self.assertEqual([method[0] for method in ordered.mock_calls], ['start', 'verify'])
        browser.assert_not_called()

    def test_project_live_probe_rechecks_target_authority(self):
        from deploy_state import release_verification

        target = {'gateway_url': 'http://deployment.example.test:31111/', 'platform': 'linux/amd64',
                  'project_release': {'id': 'preview/smart-geo', 'options': {'channel': 'test'}}}
        config = {'development': {'backend_bundle': {'services': {'smart-geo': {'deployment': {
            'enabled': True, 'target': 'test', 'targets': {'test': target}}}}}}}
        receipt = {'sha': 'a' * 40, 'target': target, 'image': 'registry.example.test/team/backend:zt-image',
                   'digest': 'sha256:' + 'b' * 64, 'config_digest': 'sha256:' + 'c' * 64,
                   'publication': {'platform_digest': 'sha256:' + 'd' * 64}}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config_path = root / 'config.json'
            config_path.write_text(json.dumps(config), encoding='utf-8')
            with (patch.object(e2e, 'CONFIG_PATH', config_path),
                  patch('project_delivery.resolve_entry', return_value={'kind': 'backend_deploy'}) as resolve,
                  patch('project_publication.verify_project_live') as probe):
                result = e2e.verify_deployment({'smart-geo': receipt}, config=config, evidence_directory=root)
                self.assertEqual(result, {'smart-geo': release_verification(receipt)})
                resolve.assert_called_once()
                probe.assert_called_once()
                self.assertEqual(probe.call_args.args[2], 'registry.example.test/team/backend@' + receipt['digest'])
                self.assertEqual(probe.call_args.kwargs['platform_digest'], receipt['publication']['platform_digest'])
                live = json.loads(config_path.read_text(encoding='utf-8'))
                live['development']['backend_bundle']['services']['smart-geo']['deployment']['enabled'] = False
                config_path.write_text(json.dumps(live), encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'authorization'):
                    e2e.verify_deployment({'smart-geo': receipt}, config=config, evidence_directory=root)
                probe.assert_called_once()

    def test_version_drift_after_agentlimb_invalidates_acceptance(self):
        options = e2e.browser_options(self.config, self.args)
        args = argparse.Namespace(startup_log=Path('frontend.log'), scenario=Path('scenario.cjs'))
        deployment = {'smart-geo': {'sha': 'a' * 40}}
        with (patch.object(e2e, 'prepare_frontend', return_value={'mode': 'started'}),
              patch.object(e2e, 'verify_deployment', side_effect=[{}, ValueError('live SHA changed')]),
              patch.object(e2e.subprocess, 'run', return_value=Mock(stdout=b'{"status": "passed"}'))):
            result = e2e.run_browser(self.config, options, args, deployment=deployment)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['reason'], 'backend-version-changed-during-acceptance')

    def test_browser_receives_only_its_login_from_the_project_configuration(self):
        login = {'username': 'tester', 'password': 'browser-fixture'}
        secrets = {'e2e': login, 'zentao': {'password': 'other-fixture'}}
        options = {'username': 'tester', 'loginFile': 'old-file.json', 'runner': 'playwright'}
        with (patch.object(e2e, 'read_credentials', return_value=secrets),
              patch.object(e2e.subprocess, 'run', return_value=Mock(stdout=b'{"status":"passed"}')) as browser):
            self.assertEqual(e2e.browser_result(options, argparse.Namespace(scenario=None)), {'status': 'passed'})
        supplied = json.loads(browser.call_args.kwargs['input'])
        self.assertEqual(supplied['loginCredentials'], login)
        self.assertNotIn('loginFile', supplied)
        self.assertNotIn('other-fixture', str(browser.call_args))

    def test_deployed_acceptance_uses_only_the_current_ledger_handoff(self):
        options = e2e.browser_options(self.config, self.args)
        options['resources'] = [{'app': 'shell'}]
        self.config['development'] = {'frontend_bundle': {'applications': {'shell': {'repository': '.'}}}}
        target = {'gateway_url': 'http://deployment.example.test:31111/', 'verification_path': '/version',
                  'registry': 'registry.example.test', 'image_repository': 'team/backend'}
        deployment = {'smart-geo': {'sha': 'a' * 40, 'target': target, 'status': 'deployed', 'service': 'smart-geo',
                                   'digest': 'sha256:' + 'a' * 64, 'image': 'registry.example.test/team/backend:1.0.1',
                                   'verification': {'sha': 'a' * 40}}}
        route = {'scope': 'fullstack', 'stages': ['backend.deploy', 'handoff', 'frontend.e2e']}
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory)
            (candidate / 'package.json').write_text('{}', encoding='utf-8')
            proof = {'source_root': str(self.workspace), 'worktree': str(candidate)}
            stages = {
                'backend.deploy': {'outcome': 'success', 'evidence': {'services': deployment}},
                'handoff': {'outcome': 'success', 'evidence': {'deployment': deployment,
                            'gateway_url': target['gateway_url'], 'backend_versions': {'smart-geo': 'a' * 40}}},
                'frontend.branch_check': {'evidence': {'repositories': {'shell': proof}}},
                'frontend.coding': {'evidence': {'versions': {'shell': 'b' * 40}}},
            }
            connection = Mock()
            connection.execute.return_value.fetchone.side_effect = [
                {'seq': 1, 'run_round': 1, 'state': 'running', 'stage': 'frontend.e2e'},
                {'phase': 'verify', 'attempt_id': 'current'},
                {'seq': 1, 'run_round': 1, 'state': 'running', 'stage': 'frontend.e2e'},
                {'phase': 'verify', 'attempt_id': 'current'},
            ]
            args = argparse.Namespace(marker='HNF-test', startup_log=candidate / 'frontend.log',
                                      candidate_workspace=None)
            with (patch.object(e2e.sqlite3, 'connect', return_value=connection),
                  patch('deploy_state.configured_targets', return_value={'smart-geo': target}),
                  patch('route_execution.read_history', return_value=(route, stages)),
                  patch('route_evidence.check_candidate', return_value=None) as verify):
                self.assertEqual(e2e.acceptance_setup(self.config, options, args), deployment)
                verify.assert_called_once_with(proof, 'b' * 40)
                self.assertEqual(options['startupWorkspace'], str(candidate.resolve()))
                self.assertEqual(options['gatewayUrl'], target['gateway_url'])
                stages['handoff']['evidence']['backend_versions']['smart-geo'] = 'c' * 40
                with self.assertRaisesRegex(ValueError, 'versions do not match'):
                    e2e.acceptance_setup(self.config, options, args)


if __name__ == '__main__':
    unittest.main()
