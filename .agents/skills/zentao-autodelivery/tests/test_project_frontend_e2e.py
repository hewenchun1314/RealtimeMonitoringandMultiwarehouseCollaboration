from contextlib import closing
from datetime import timedelta
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import agentlimb_e2e as runner
import frontend_e2e_runner
from ledger import Ledger, SCHEMA
from route_evidence import agentlimb_receipt_error, project_e2e_receipt_matches
from stage_runner import utc_now


class ProjectFrontendTests(unittest.TestCase):
    def test_standalone_profile_requires_no_login_or_work_area(self):
        data = {'origin': 'http://127.0.0.1:5011', 'start_command': ['python', '-m', 'http.server', '5011'],
                'diagnostic_prefixes': ['/api/']}
        profile = runner.project_e2e_profile(data, {'web': 'a' * 40})
        self.assertEqual(profile['application_ports'], {'web': 5011})
        self.assertEqual(profile['startup_ports'], [5011])
        self.assertNotIn('login', profile)
        self.assertNotIn('work_area_path', profile)

    def test_project_login_uses_host_username(self):
        profile = {'origin': 'http://127.0.0.1:5011', 'start_command': ['npm', 'start'],
                   'login': {'path': '/login'},
                   'selectors': {'username': '#user', 'password': '#password', 'submit': '#submit'}}
        config = {'workspaces': {'frontend': '.'}, 'e2e': {'login': {'username': 'fixture-user'}},
                  'runtime': {'project_delivery_mode': 'agents_v1',
                              'project_delivery_e2e_executor': [sys.executable, 'fixture']}}
        with TemporaryDirectory() as temporary:
            directory = Path(temporary).resolve()
            config_path = directory / 'project.json'
            config_path.write_text(json.dumps(config), encoding='utf-8')
            args = SimpleNamespace(startup_log=directory / 'startup.log', scenario=None, profile=None,
                                   marker=None, base_url=None)
            entry = {'owner': 'frontend:web', 'sha': 'a' * 40, 'script': 'entry.py',
                     'repository': str(directory)}
            with patch.object(runner, 'CONFIG_PATH', config_path), \
                    patch('project_delivery.resolve_entry', return_value=entry), \
                    patch('project_delivery.execute_entry', return_value=profile) as execute:
                _, options, _ = runner.project_browser_options(config, args)
            self.assertEqual(options['username'], 'fixture-user')
            self.assertEqual(options['loginPath'], '/login')
            self.assertNotIn('username', execute.call_args.args[1])

    def test_project_profile_rejects_invalid_listener_and_ambiguous_apps(self):
        for data in ({'origin': 'http://10.0.0.1:5011'},
                     {'origin': 'http://localhost:5011', 'application_ports': {'web': 5011, 'other': 5011}}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                runner.project_e2e_profile({**data, 'start_command': ['npm', 'start']},
                                           {'web': 'a' * 40, 'other': 'b' * 40})

    def test_candidate_executor_must_be_present_and_still_authorized(self):
        key = 'project_delivery_e2e_executor'
        admitted = {'runtime': {key: [sys.executable, 'fixture']}}
        self.assertEqual(runner.project_e2e_executor(admitted, admitted), [sys.executable, 'fixture'])
        for current in ({}, {'runtime': {key: [sys.executable, 'different']}}):
            with self.subTest(current=current), self.assertRaisesRegex(ValueError, 'isolated startup executor'):
                runner.project_e2e_executor(admitted, current)

    def test_project_browser_receipt_requires_exact_owned_application_ports(self):
        options = {'candidateVersions': {'web': 'a' * 40}, 'projectListeners': {'web': 5011}}
        launch = {'web': 123}
        valid = {'candidate_resources': [{'app': 'web', 'url': 'http://localhost:5011/?test=x'}]}
        stale = {'candidate_resources': [{'app': 'web', 'url': 'http://localhost:5012/'}]}
        self.assertTrue(runner.project_resource_evidence(options, valid, launch, launch))
        self.assertFalse(runner.project_resource_evidence(options, stale, launch, launch))
        self.assertFalse(runner.project_resource_evidence(options, valid, launch, {'web': 456}))

    def test_forged_or_replayed_final_receipt_cannot_replace_supervised_browser_output(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary).resolve()
            current = 'a' * 32
            marker = '7' * 20
            directory = folder / 'host-run' / current / 'e2e-host'
            directory.mkdir(parents=True)
            stage_result, stdout = directory / 'result.json', directory / 'stdout.log'
            host = {'outcome': 'success', 'receipt_path': str(stage_result), 'stop_confirmed': True,
                    'stop_evidence': {'owned_processes_active_after_stop': 0}}
            output = {'runner': 'playwright', 'marker': marker, 'attempt_id': current, 'status': 'passed',
                      'stage': 'acceptance', 'versions': {'web': 'c' * 40}, 'scenario_cases': [],
                      'version_attestation': 'launch', 'candidate_resources': [], 'project_entry': {}, 'entry_path': '/'}
            final = {**output, 'host_run': host}
            self.assertFalse(project_e2e_receipt_matches(final, folder, marker, current, 'passed'))
            stage_result.write_text(json.dumps({**host, 'attempt_id': current, 'phase': 'e2e-host',
                                                'stdout_path': str(stdout)}), encoding='utf8')
            stdout.write_text(json.dumps({**output, 'attempt_id': 'b' * 32}), encoding='utf8')
            self.assertFalse(project_e2e_receipt_matches(final, folder, marker, current, 'passed'))
            stdout.write_text(json.dumps(output), encoding='utf8')
            self.assertTrue(project_e2e_receipt_matches(final, folder, marker, current, 'passed'))
            self.assertFalse(project_e2e_receipt_matches({**final, 'versions': {'web': 'd' * 40}}, folder,
                                                        marker, current, 'passed'))

    @unittest.skipUnless(os.getenv('ZENTAO_PLAYWRIGHT_MODULE'), 'Provide the host Playwright module to use a real browser')
    def test_single_repository_python_server_runs_host_browser_and_releases_its_port(self):
        with TemporaryDirectory() as temporary, socket.socket() as reservation:
            root = Path(temporary).resolve()
            reservation.bind(('127.0.0.1', 0))
            port = reservation.getsockname()[1]
            repo = root / 'frontend-zone' / 'web'
            repo.mkdir(parents=True)

            def git(*argv):
                return subprocess.check_output(['git', '-C', str(repo), *argv], text=True).strip()

            git('init', '-q')
            git('config', 'user.name', 'Test')
            git('config', 'user.email', 'fixture@example.invalid')
            (repo / 'AGENTS.md').write_text('```zentao-delivery\n{"frontend_e2e":["python","entry.py"]}\n```\n',
                                           encoding='utf8')
            (repo / 'entry.py').write_text(
                'from pathlib import Path\nimport json,sys\n'
                'request=json.loads(Path(sys.argv[2]).read_text(encoding="utf8"))\n'
                'assert request["operation"]=="frontend_e2e" and request["gateway"] is None\n'
                'assert list(request["versions"])==["web"]\n'
                f'Path(sys.argv[4]).write_text(json.dumps({{"origin":"http://127.0.0.1:{port}",'
                f'"start_command":[sys.executable,"-B","startup.py","{port}","--bind","127.0.0.1"]}}),encoding="utf8")\n',
                encoding='utf8')
            (repo / 'startup.py').write_text(
                'import os,runpy\nfrom pathlib import Path\n'
                'assert "ZENTAO_FIXTURE_PUBLISH_SECRET" not in os.environ\n'
                'assert "DOCKER_CONFIG" not in os.environ and "KUBECONFIG" not in os.environ\n'
                'assert Path(os.environ["HOME"]).name=="frontend-runtime-home"\n'
                'runpy.run_module("http.server",run_name="__main__")\n', encoding='utf8')
            (repo / 'index.html').write_text('<html><meta charset="utf-8"><h1 id="sample">独立页面</h1></html>',
                                            encoding='utf8')
            git('add', '.')
            git('commit', '--no-gpg-sign', '-qm', 'standalone application')
            sha, branch = git('rev-parse', 'HEAD'), git('branch', '--show-current')
            shim = root / 'launcher.py'
            shim.write_text(
                'from pathlib import Path\nimport json,sys,subprocess\n'
                'launch=json.loads(Path(sys.argv[2]).read_text(encoding="utf8"))\n'
                'if launch["operation"]=="frontend_e2e_start":\n'
                ' assert Path(launch["cwd"]).name=="web"\n'
                ' assert Path(launch["cwd"]).parent==Path(launch["source_root"])\n'
                ' assert Path(launch["output"]).name=="frontend-runtime"\n'
                ' assert Path(launch["env"]["HOME"]).parent==Path(launch["output"])\n'
                ' subprocess.run(launch["argv"],cwd=launch["cwd"],env=launch["env"],check=True)\n'
                'else:\n'
                ' subprocess.run([sys.executable,*launch["argv"][1:]],cwd=launch["cwd"],check=True)\n',
                encoding='utf8')
            config = {'workspaces': {'frontend': 'frontend-zone'}, 'e2e': {'enabled': True, 'after_integration': True},
                      'development': {'frontend_bundle': {'applications': {'web': {'repository': 'web', 'branch': branch}}}},
                      'runtime': {'project_delivery_mode': 'agents_v1', 'project_delivery_sources': {'frontend:web': sha},
                                  'project_delivery_executor': [sys.executable, str(shim)],
                                  'project_delivery_e2e_executor': [sys.executable, str(shim)]}}
            config_path, db = root / 'config.json', root / 'ledger.sqlite3'
            config_path.write_text(json.dumps(config), encoding='utf8')
            attempt, marker = 'a' * 32, '7' * 20
            route = {'post_merge_e2e': True, 'stages': ['frontend.branch_check', 'frontend.integration', 'frontend.e2e'],
                     'scope': 'frontend_only'}
            evidence = {'split': {'evidence': {}, 'route': route}, 'frontend.branch_check': {
                'evidence': {'repositories': {'web': {'source_root': str(repo), 'target_branch': branch}}}},
                'frontend.integration': {'evidence': {'merged_versions': {'web': sha}}}}
            deadline = (utc_now() + timedelta(minutes=3)).isoformat()
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.executescript(SCHEMA)
                conn.execute('''INSERT INTO work_items(seq,instance,project_id,kind,item_id,title,assigned_to,source_status,
                    eligible,observed_at,state,marker,config_snapshot,chat_id,request_id,stage)
                    VALUES(1,'fixture','1','bug','2','test','account','active',1,'now','running',?,?,
                           'chat','dispatch','frontend.e2e')''', (marker, json.dumps(config)))
                conn.execute('''INSERT INTO dispatches(request_id,item_seq,desktop_project_id,state,expires_at)
                    VALUES('dispatch',1,'project','started',?)''', (deadline,))
                for stage, result in evidence.items():
                    conn.execute('''INSERT INTO attempts(attempt_id,item_seq,run_round,stage,retry_number,started_at,phase,
                        phase_started_at,outcome,result) VALUES(?,1,1,?,0,'now','verify','now','success',?)''',
                        (stage, stage, json.dumps({'summary': '', **result})))
                conn.execute('''INSERT INTO attempts(attempt_id,item_seq,run_round,stage,retry_number,started_at,
                    deadline_at,phase,phase_started_at) VALUES(?,1,1,'frontend.e2e',0,'now',?,'verify','now')''',
                    (attempt, deadline))
            output = root / 'items' / marker / 'frontend' / ('e2e-' + attempt)
            output.mkdir(parents=True)
            scenario = {'entry_path': '/', 'cases': [{'name': 'standalone', 'steps': [{'action': 'navigate', 'path': '/'},
                {'action': 'assert-text', 'selector': '#sample', 'text': '独立页面'}]}]}
            (output / 'scenario.json').write_text(json.dumps(scenario), encoding='utf8')
            (output / 'host-request.json').write_text(json.dumps({'attempt_id': attempt,
                'scenario': f'frontend/e2e-{attempt}/scenario.json'}), encoding='utf8')
            reservation.close()
            env = {'ZENTAO_DELIVERY_CONFIG': str(config_path), 'ZENTAO_DELIVERY_DATABASE': str(db),
                   'ZENTAO_FIXTURE_PUBLISH_SECRET': 'unused', 'DOCKER_CONFIG': 'fixture-docker', 'KUBECONFIG': 'fixture-kube'}
            with patch.dict(os.environ, env), \
                    patch.object(frontend_e2e_runner, 'owns_slot', return_value=True):
                result = frontend_e2e_runner.run_frontend_e2e(marker, db, config_path, root)
            report = json.loads((output / 'playwright.json').read_text(encoding='utf8'))
            self.assertEqual(result['result'], 'passed', report)
            self.assertEqual(report['versions'], {'web': sha})
            self.assertEqual(report['scenario_cases'], [{'name': 'standalone', 'status': 'passed'}])
            self.assertEqual(report['source_cleanup'], 'removed')
            self.assertFalse(runner.port_open('127.0.0.1', port))
            with closing(sqlite3.connect(db)) as conn:
                conn.row_factory = sqlite3.Row
                store = Ledger(conn, config, utc_now())
                item = conn.execute('SELECT * FROM work_items').fetchone()
                receipt = {'browser_receipt': str(output / 'playwright.json')}
                self.assertIsNone(agentlimb_receipt_error(store, item, attempt, receipt, 'passed', root))


if __name__ == '__main__':
    unittest.main()
