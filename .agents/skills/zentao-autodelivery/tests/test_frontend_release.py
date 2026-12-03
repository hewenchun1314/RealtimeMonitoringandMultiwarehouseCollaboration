from datetime import datetime, timezone
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from delivery_scope import route_stages
from deploy_control import deployment_action
from deploy_state import validate_frontend_release
from frontend_release import DeploymentError, build_archive, publish, read_remote, release_base, tag_for
from ledger import Ledger, encode, transaction
from execution import attempt_start
from frontend_release_runner import prepare_project_release, run_frontend_release
from worker import dispatch_work_item


class FrontendRouteTests(unittest.TestCase):
    def test_project_overlay_reads_baseline_through_the_project_entry(self):
        repository = 'registry.example/project/web'
        request = {'settings': {'image_repository': repository, 'platform': 'linux/amd64',
                                'base_image': repository + '@sha256:' + 'a' * 64,
                                'base_image_source': 'deployment'},
                   'project_entry': {'sha': 'c' * 40}, 'project_push_entry': {}, 'project_deploy_entry': {},
                   'applications': {'app': {'path': '.', 'sha': 'a' * 40}}}
        baseline = {'resolved_base_image': repository + '@sha256:' + 'd' * 64,
                    'expected_previous_image': repository + ':previous'}
        read = Mock(return_value=baseline)
        module = SimpleNamespace(read_project_baseline=read)
        with (tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {'project_publication': module}),
              patch('frontend_release_runner.read_overlay_base', side_effect=AssertionError('legacy probe'))):
            prepared = prepare_project_release(request, Path(directory))
            repeated = prepare_project_release(request, Path(directory))
        read.assert_called_once_with(request)
        self.assertEqual(prepared, repeated)
        self.assertEqual(prepared['resolved_base_image'], baseline['resolved_base_image'])

    def test_project_publisher_uses_release_entries_without_builtin_network_calls(self):
        sha = 'a' * 40
        request = {'settings': {'image_repository': 'registry.example/project/web', 'platform': 'linux/amd64'},
                   'applications': {'web': {'path': '.', 'sha': sha, 'branch': 'main', 'repository': 'web'}},
                   'project_entry': {'sha': 'b' * 40}, 'project_push_entry': {}, 'project_deploy_entry': {},
                   'project_target': {'id': 'project-target'}, 'attempt_id': 'attempt'}
        request['expected_image_tag'] = tag_for(request)
        release = Mock(return_value={'status': 'published'})
        module = SimpleNamespace(run_publication=release)
        with (tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {'project_publication': module}),
              patch('frontend_release.synchronize_branch', return_value=sha),
              patch('frontend_release.Kubernetes', side_effect=AssertionError('legacy target')),
              patch('frontend_release.current_image', side_effect=AssertionError('legacy target read')),
              patch('frontend_release.remote_image', side_effect=AssertionError('legacy registry read'))):
            journal = Path(directory) / 'receipt.json'
            self.assertEqual(publish(request, journal), {'status': 'published'})
        self.assertEqual(release.call_args.args, (request, journal))
        self.assertEqual(release.call_args.kwargs['versions'], {'web': sha})
        self.assertEqual(release.call_args.kwargs['facts']['remote_versions'], {'web': sha})

    def test_project_publisher_honors_image_reuse_mode(self):
        sha = 'a' * 40
        request = {'settings': {'image_repository': 'registry.example/project/web', 'platform': 'linux/amd64',
                                'image_mode': 'reuse'},
                   'applications': {'web': {'path': '.', 'sha': sha, 'branch': 'main', 'repository': 'web'}},
                   'project_entry': {'sha': 'b' * 40}, 'project_push_entry': {}, 'attempt_id': 'attempt'}
        request['expected_image_tag'] = tag_for(request)

        def missing_image(*args, **kwargs):
            return kwargs['build'](Path('.'))

        module = SimpleNamespace(run_publication=missing_image)
        with (patch.dict(sys.modules, {'project_publication': module}),
              patch('frontend_release.synchronize_branch', return_value=sha),
              patch('frontend_release.project_frontend_archive', side_effect=AssertionError('unexpected build')),
              self.assertRaisesRegex(DeploymentError, '复用模式')):
            publish(request, Path('unused.json'))

    def test_agents_release_config_and_tag_allow_full_image_without_legacy_fields(self):
        settings = {'enabled': True, 'image_repository': 'registry.example/team/web', 'platform': 'linux/amd64'}
        validate_frontend_release({'runtime': {'project_delivery_mode': 'agents_v1'},
                                   'development': {'frontend_bundle': {'deployment': settings}}})
        request = {'settings': settings, 'project_entry': {'sha': 'c' * 40},
                   'applications': {'web': {'sha': 'a' * 40, 'path': '.'}}}
        tag = tag_for(request)
        self.assertRegex(tag, r'^registry\.example/team/web:zt-[0-9a-f]{32}$')
        self.assertEqual(tag_for({**request, 'attempt_id': 'retry'}), tag)
        self.assertNotEqual(tag_for({**request, 'project_entry': {'sha': 'd' * 40}}), tag)
        revised_runtime = {**request, 'project_entry': {'sha': 'c' * 40, 'executor': ['isolated-builder', 'v2']}}
        self.assertNotEqual(tag_for(revised_runtime), tag)

    def test_project_release_profile_controls_image_tag(self):
        request = {
            'marker': 'fixture',
            'applications': {'app': {'sha': 'a' * 40}},
            'settings': {
                'base_image': 'registry.example/team/web@sha256:' + 'b' * 64,
                'image_repository': 'registry.example/team/web',
                'platform': 'linux/amd64',
                'toolchain': {'profile': 'another-project'},
            },
        }
        self.assertTrue(tag_for(request).endswith('-another-project'))

    def test_rollout_overlay_captures_actual_immutable_base_once_for_retries(self):
        repository = 'registry.example/project/web'
        probe = repository + '@sha256:' + 'b' * 64
        actual = repository + '@sha256:' + 'd' * 64
        request = {'settings': {'image_repository': repository, 'platform': 'linux/amd64',
                                'base_image': probe, 'base_image_source': 'deployment'},
                   'project_entry': {'sha': 'c' * 40}, 'applications': {'app': {'path': '.', 'sha': 'a' * 40}}}
        baseline = {'resolved_base_image': actual, 'expected_previous_image': repository + ':prior'}
        with tempfile.TemporaryDirectory() as directory, patch('frontend_release_runner.read_overlay_base',
                                                                return_value=baseline) as read:
            prepared = prepare_project_release(request, Path(directory))
            retry = prepare_project_release({**request, 'attempt_id': 'retry'}, Path(directory))
            read.assert_called_once_with(request)
        self.assertEqual(prepared['resolved_base_image'], actual)
        self.assertEqual(prepared['expected_image_tag'], retry['expected_image_tag'])
        self.assertNotEqual(prepared['expected_image_tag'], tag_for(request))

    def test_build_uses_the_same_project_files_as_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            settings = {'platform': 'linux/amd64', 'base_image': 'fixture',
                        'toolchain': {'manifest': 'project-apps.cjs', 'branches': 'project-branches.cjs',
                                      'patch_script': 'project-patch.py'}}
            with patch('frontend_release.command',
                       return_value=SimpleNamespace(stdout='sha256:' + 'a' * 64)), \
                    patch('frontend_release.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run:
                build_archive({'settings': settings, 'applications': {}, 'release_dir': tmp}, folder)
            argv = run.call_args.args[0]
            for flag, filename in (('--manifest', 'project-apps.cjs'), ('--branches', 'project-branches.cjs'),
                                   ('--patch-script', 'project-patch.py')):
                self.assertIn(flag, argv)
                self.assertEqual(argv[argv.index(flag) + 1], str(folder / filename))

    def test_default_project_files_work_with_older_bundle_builder(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            settings = {'platform': 'linux/amd64', 'base_image': 'fixture',
                        'toolchain': {'manifest': 'aggregation-platform-bundle.manifest.cjs',
                                      'patch_script': 'patch_image_html_dirs.py'}}
            with patch('frontend_release.command',
                       return_value=SimpleNamespace(stdout='sha256:' + 'a' * 64)), \
                    patch('frontend_release.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run:
                build_archive({'settings': settings, 'applications': {}, 'release_dir': tmp}, folder)
            argv = run.call_args.args[0]
            self.assertIn('--branches', argv)
            self.assertNotIn('--manifest', argv)
            self.assertNotIn('--patch-script', argv)

    def test_frontend_release_follows_integration_in_both_frontend_routes(self):
        for scope in ('frontend_only', 'fullstack', 'backend_only'):
            with self.subTest(scope=scope):
                self.assertNotIn('frontend.deploy', route_stages(scope))
                stages = route_stages(scope, frontend_deploy_enabled=True)
                if scope == 'backend_only':
                    self.assertNotIn('frontend.deploy', stages)
                else:
                    self.assertEqual(stages[-2:], ('frontend.integration', 'frontend.deploy'))

    def test_windows_worker_dispatches_the_frontend_publisher_then_resumes_chat(self):
        pending = [{'status': 'deployment_pending', 'stage': 'frontend.deploy'},
                   *[{'status': 'deployment_not_pending'}] * 2]
        launches = [({'receipt_path': 'resumed', 'outcome': 'success', 'stop_confirmed': True}, None)]
        with (patch('worker.deployment_action', side_effect=pending),
              patch('worker.read_item', return_value={'state': 'running', 'chat_id': 'fixture'}),
              patch('worker.runtime_check', return_value={'status': 'runtime_unattended'}),
              patch('worker.run_deployment') as backend,
              patch('worker.run_frontend_release', return_value={'status': 'attempt_finished'}) as frontend):
            result = dispatch_work_item('fixture', lambda _: launches.pop(), recover_deployment=True)
        backend.assert_not_called()
        frontend.assert_called_once()
        self.assertEqual(result['receipt'], 'resumed')
        self.assertEqual(result['frontend_deployment']['status'], 'attempt_finished')


class FrontendPushTests(unittest.TestCase):
    def git(self, root, *args):
        return subprocess.check_output(['git', *args], cwd=root, text=True,
                                       stderr=subprocess.DEVNULL).strip()

    def test_publish_exact_commit_and_reuse_remote_descendant(self):
        from frontend_release import synchronize_branch

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            remote = root / 'remote.git'
            source = root / 'source'
            source.mkdir()
            self.git(root, 'init', '--bare', str(remote))
            self.git(source, 'init', '-b', 'AI-development')
            self.git(source, 'config', 'user.email', 'fixture@example.invalid')
            self.git(source, 'config', 'user.name', 'fixture')
            self.git(source, 'remote', 'add', 'origin', str(remote))
            self.git(source, 'commit', '--allow-empty', '-m', 'first')
            first = self.git(source, 'rev-parse', 'HEAD')
            self.git(source, 'commit', '--allow-empty', '-m', 'second')
            second = self.git(source, 'rev-parse', 'HEAD')
            self.assertEqual(synchronize_branch(source, 'AI-development', first), first)
            self.assertEqual(synchronize_branch(source, 'AI-development', second), second)
            self.assertEqual(synchronize_branch(source, 'AI-development', first), second)
            self.assertEqual(self.git(remote, 'rev-parse', 'refs/heads/AI-development'), second)
            self.git(source, 'checkout', '-b', 'diverged', first)
            self.git(source, 'commit', '--allow-empty', '-m', 'diverged')
            diverged = self.git(source, 'rev-parse', 'HEAD')
            self.git(source, 'branch', '-f', 'AI-development', diverged)
            with self.assertRaisesRegex(DeploymentError, 'diverged'):
                synchronize_branch(source, 'AI-development', diverged)
            self.assertEqual(self.git(remote, 'rev-parse', 'refs/heads/AI-development'), second)

    def test_remote_tip_moving_during_fetch_retries(self):
        before = 'a' * 40
        after = 'b' * 40
        with (patch('frontend_release.remote_tip', side_effect=[before, after, after, after]),
              patch('frontend_release.git', side_effect=[SimpleNamespace(returncode=0),
                    SimpleNamespace(returncode=0), SimpleNamespace(stdout='commit\n')]) as git):
            self.assertEqual(read_remote(Path('.'), 'refs/heads/AI-development'), after)
        self.assertEqual(git.call_count, 3)


class FrontendPublisherTests(unittest.TestCase):
    config_digest = 'sha256:' + 'c' * 64
    digest = 'sha256:' + 'd' * 64
    request = {
        'marker': 'fixture',
        'settings': {'image_repository': 'registry.example.test/internalrd/web',
                     'base_image': 'registry.example.test/internalrd/web@sha256:' + 'b' * 64,
                     'platform': 'linux/amd64'},
        'applications': {
            'aggregation-platform': {'repository': 'root', 'branch': 'AI-development', 'sha': 'a' * 40},
            'shell-hub': {'repository': 'child', 'branch': 'AI-development', 'sha': 'b' * 40},
        },
    }

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.journal = Path(directory.name) / 'receipt.json'
        self.events = []

    def test_project_image_rechecks_authority_and_skips_legacy_toolchain(self):
        request = {'settings': {'image_repository': self.request['settings']['image_repository'],
                                'platform': 'linux/amd64'}, 'attempt_id': 'attempt',
                   'project_entry': {'sha': 'e' * 40}, 'git_push_verified': True,
                   'applications': {'web': {'repository': 'root', 'path': '.',
                                             'branch': 'main', 'sha': 'a' * 40}}}
        request['expected_image_tag'] = tag_for(request)
        def docker(*args):
            self.events.append(args[1])
            return SimpleNamespace(stdout=self.config_digest + ' linux/amd64')

        with (patch('frontend_release.project_frontend_archive', return_value=(Path('image.tar'), self.config_digest)),
              patch('frontend_release.verify_toolchain') as legacy,
              patch('frontend_release.synchronize_branch', return_value='a' * 40) as source,
              patch('frontend_release.remote_image', return_value=None),
              patch('frontend_release.command', side_effect=docker),
              patch('frontend_release.authorize_publish', side_effect=[None, ValueError('publication revoked')])):
            with self.assertRaisesRegex(ValueError, 'publication revoked'):
                publish(request, self.journal)
        legacy.assert_not_called()
        self.assertEqual(source.call_args.kwargs, {'allow_push': False})
        self.assertNotIn('push', self.events)

    def test_push_then_build_and_retry_from_registry(self):
        observed = {'digest': self.digest, 'config_digest': self.config_digest}

        def synchronize(root, branch, sha):
            self.events.append('source:' + root.name)
            return sha

        def docker(*args):
            self.events.append(args[1])
            if args[1] == 'push':
                saved = json.loads(self.journal.read_text(encoding='utf-8'))
                self.assertEqual(saved['config_digest'], self.config_digest)
                self.assertNotIn('digest', saved)
                raise DeploymentError('launcher interrupted during push')
            return SimpleNamespace(stdout=self.config_digest + ' linux/amd64')

        with (patch('frontend_release.verify_toolchain'),
              patch('frontend_release.synchronize_branch', side_effect=synchronize),
              patch('frontend_release.build_archive',
                    side_effect=lambda *_: self.events.append('build') or Path('fixture.tar')) as build,
              patch('frontend_release.archive_config', return_value=self.config_digest),
              patch('frontend_release.command', side_effect=docker),
              patch('frontend_release.remote_image', side_effect=[None, observed])):
            with self.assertRaisesRegex(DeploymentError, 'interrupted'):
                publish(self.request, self.journal)
            reuse = {**self.request, 'settings': {**self.request['settings'], 'image_mode': 'reuse'}}
            publish(reuse, self.journal)
        self.assertEqual(self.events, ['source:root', 'source:child', 'build', 'load', 'image',
                                       'tag', 'push', 'source:root', 'source:child'])
        build.assert_called_once()
        receipt = json.loads(self.journal.read_text(encoding='utf-8'))
        self.assertEqual(receipt['digest'], self.digest)
        self.assertTrue(receipt['image'].endswith('-zentao-ai-development'))

    def test_build_permitted_with_unrelated_live_frontend(self):
        import socket
        with (socket.socket() as external, patch('frontend_release.verify_toolchain'),
              patch('frontend_release.synchronize_branch', side_effect=lambda _, __, sha: sha),
              patch('frontend_release.remote_image', return_value=None),
              patch('frontend_release.build_archive', side_effect=DeploymentError('reached build')) as build):
            external.bind(('127.0.0.1', 0))
            external.listen()
            request = {**self.request, 'settings': {**self.request['settings'], 'local_ports': [external.getsockname()[1]]}}
            with self.assertRaisesRegex(DeploymentError, 'reached build'):
                publish(request, self.journal)
            build.assert_called_once()
            with socket.create_connection(external.getsockname(), timeout=1):
                pass

    def test_tag_and_digest_baseline_keeps_the_original_template_for_rollout(self):
        settings = {**self.request['settings'], 'rancher': {'container': 'web'}}
        repo = settings['image_repository']
        before = repo + ':100.1.16-release@' + self.digest
        with (patch('frontend_release.current_image', return_value=before),
              patch('frontend_release.remote_image', return_value={'digest': self.digest}) as read):
            self.assertEqual(release_base(settings, {}), (repo + '@' + self.digest, before))
            read.assert_called_once_with(before, settings['platform'])
        for invalid in [before.replace(repo, repo + '-other'), before + '!', repo + ':@' + self.digest]:
            with (self.subTest(invalid=invalid), patch('frontend_release.current_image', return_value=invalid),
                  patch('frontend_release.remote_image') as read, self.assertRaises(DeploymentError)):
                try:
                    release_base(settings, {})
                finally:
                    read.assert_not_called()

    def test_direct_rollout_resumes_after_patch_without_pushing_or_patching_twice(self):
        target = {'kube_server': 'https://rancher.example/k8s/clusters/test', 'kube_context': 'test'}
        settings = {**self.request['settings'], 'rancher': target}
        request = {**self.request, 'settings': settings}
        repo = settings['image_repository']
        base_digest = 'sha256:' + 'e' * 64
        before, after = repo + '@' + base_digest, repo + '@' + self.digest
        observed = {'digest': self.digest, 'config_digest': self.config_digest, 'platform_digest': self.digest}
        with (patch('frontend_release.Kubernetes') as kubernetes,
              patch('frontend_release.verify_toolchain'), patch('frontend_release.synchronize_branch', return_value='a'*40),
              patch('frontend_release.build_archive', return_value=Path('fixture.tar')) as build,
              patch('frontend_release.archive_config', return_value=self.config_digest),
              patch('frontend_release.command', return_value=SimpleNamespace(stdout=self.config_digest + ' linux/amd64')) as command,
              patch('frontend_release.remote_image', side_effect=[{'digest': base_digest}, None, observed, observed]),
              patch('frontend_release.update_and_verify') as mcp):
            kube = kubernetes.return_value
            kube.uid = 'original'
            kube.preflight.return_value = before
            kube.current_image.side_effect = [before, after]
            kube.verify_rollout.side_effect = [DeploymentError('read interrupted'), {'image': after}]
            with self.assertRaisesRegex(DeploymentError, 'read interrupted'):
                publish(request, self.journal)
            publish(request, self.journal)
            kube.update.assert_called_once_with(before, after)
            self.assertEqual(kube.verify_rollout.call_count, 2)
            self.assertEqual(sum(call.args[:2] == ('docker', 'push') for call in command.call_args_list), 1)
            self.assertEqual(json.loads(self.journal.read_text())['deployment_uid'], 'original')
            build.assert_called_once()
            mcp.assert_not_called()

    def test_partial_bundle_uses_live_base_and_reuses_harbor_after_rollout_failure(self):
        settings = {**self.request['settings'], 'rancher': {
            'mcp_url': 'http://127.0.0.1:40140/mcp', 'namespace': 'internalrd',
            'deployment': 'web', 'container': 'web', 'cluster_id': 'cluster',
        }}
        request = {**self.request, 'settings': settings}
        repo = settings['image_repository']
        live_base = 'sha256:' + 'e' * 64
        old_ref = repo + '@' + live_base
        new_ref = repo + '@' + self.digest
        observed = {'digest': self.digest, 'config_digest': self.config_digest}
        proof = {'image': new_ref, 'ready_replicas': 1, 'previous_pods': ['old'], 'pods': ['new']}

        def build(release, _):
            self.assertEqual(release['settings']['base_image'], old_ref)
            return Path('fixture.tar')

        def deploy(target, image, receipt, record):
            self.assertEqual(target, settings['rancher'])
            self.assertEqual(image, new_ref)
            self.assertEqual(receipt['expected_previous_image'], old_ref)
            if 'mcp_baseline' not in receipt:
                record(mcp_baseline={'previous_image': old_ref, 'previous_pods': ['old'], 'desired_replicas': 1})
                raise DeploymentError('rollout interrupted')
            return proof

        with (patch('frontend_release.verify_toolchain'),
              patch('frontend_release.synchronize_branch', side_effect=lambda _, __, sha: sha),
              patch('frontend_release.current_image', return_value=old_ref) as current,
              patch('frontend_release.build_archive', side_effect=build) as archive,
              patch('frontend_release.archive_config', return_value=self.config_digest),
              patch('frontend_release.command', return_value=SimpleNamespace(
                  stdout=self.config_digest + ' linux/amd64')),
              patch('frontend_release.remote_image', side_effect=[
                  {'digest': live_base}, None, observed, observed, {**observed, 'digest': 'sha256:' + 'f' * 64}]),
              patch('frontend_release.update_and_verify', side_effect=deploy)):
            with self.assertRaisesRegex(DeploymentError, 'interrupted'):
                publish(request, self.journal)
            publish(request, self.journal)
            with self.assertRaisesRegex(DeploymentError, 'digest changed'):
                publish(request, self.journal)
        current.assert_called_once()
        archive.assert_called_once()
        receipt = json.loads(self.journal.read_text(encoding='utf-8'))
        self.assertEqual(receipt['base_image'], old_ref)
        self.assertEqual(receipt['rancher'], {'target': settings['rancher'], 'pod_verification': proof})


class FrontendLedgerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config_path = self.root / '.agents' / 'zentao-project.json'
        self.config_path.parent.mkdir()
        self.database = self.root / 'ledger.sqlite3'
        self.config = json.loads((Path(__file__).resolve().parents[3] / 'zentao-project.json').read_text(
            encoding='utf-8'))
        self.config['runtime']['split_task_sync'] = False
        settings = {**FrontendPublisherTests.request['settings'], 'enabled': True}
        self.config['development']['frontend_bundle']['deployment'] = settings
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        self.sha = 'a' * 40

    def setup_item(self, seq, *, validated=True, post_merge=False, application='shell-hub'):
        marker = f'fixture-{seq}'
        stages = route_stages('frontend_only', frontend_deploy_enabled=True, post_merge_e2e=post_merge)
        route = {'scope': 'frontend_only', 'source': 'config', 'tasks': {'backend': [], 'frontend': []},
                 'e2e_enabled': True, 'blockers': [], 'stages': stages, 'post_merge_e2e': post_merge}
        before = {'split': {}, 'frontend.plan': {'applications': [application]},
                  'frontend.integration': {'merged_versions': {application: self.sha}}}
        with transaction(self.database) as conn:
            conn.execute("""INSERT INTO work_items(seq,instance,project_id,kind,item_id,title,assigned_to,
                         source_status,eligible,observed_at,state,marker,config_snapshot,chat_id,request_id,stage)
                         VALUES(?, 'fixture', '1','story',?,'task','worker','active',1,'','running',?,?,?,?,
                                'frontend.deploy')""",
                         (seq, str(seq), marker, encode({**self.config, 'workflow_version': 2}),
                          f'chat-{seq}', f'request-{seq}'))
            conn.execute("INSERT INTO dispatches VALUES(?,?,'desktop','started','')", (f'request-{seq}', seq))
            for stage in stages[:-1]:
                result = {'summary': stage, 'evidence': before.get(stage, {}),
                          'phase': 'verify', 'terminal_step': True}
                if stage == 'split':
                    result['route'] = route
                failed = stage == 'frontend.e2e' and not validated
                if stage == 'frontend.e2e' and post_merge:
                    result['release_versions'] = {application: self.sha}
                conn.execute("""INSERT INTO attempts(attempt_id,item_seq,run_round,stage,retry_number,
                             started_at,ended_at,outcome,result,phase,phase_started_at)
                             VALUES(?,?,1,?,0,'','',?,?,'verify','')""",
                             (f'{marker}-{stage}', seq, stage, 'failed' if failed else 'success', encode(result)))
        return marker

    def action(self, operation, marker, **kwargs):
        return deployment_action(operation, marker, self.database, self.config_path, **kwargs)

    def register_standalone_repository(self, entries):
        repository = self.root / 'frontend'
        repository.mkdir()
        git = ['git', '-C', str(repository)]
        options = {'capture_output': True, 'check': True}
        subprocess.run([*git, 'init', '-b', 'main'], **options)
        declaration = {kind: ['python', 'image.py'] for kind in entries}
        (repository / 'AGENTS.md').write_text(f'```zentao-delivery\n{json.dumps(declaration)}\n```\n', encoding='utf-8')
        (repository / 'image.py').write_text('# fixture script\n', encoding='utf-8')
        subprocess.run([*git, 'add', '.'], **options)
        subprocess.run([*git, '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-m', 'fixture'], **options)
        self.sha = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
        self.config['runtime'].update(project_delivery_mode='agents_v1', project_delivery_executor=[sys.executable],
                                      project_delivery_e2e_executor=[sys.executable, 'fixture-e2e'],
                                      project_delivery_sources={'frontend:web': self.sha})
        self.config['workspaces']['frontend'] = '../frontend'
        bundle = self.config['development']['frontend_bundle']
        bundle['applications'] = {'web': {'branch': 'main', 'repository': '.'}}
        bundle['deployment'].pop('base_image')

    def test_runner_accepts_standalone_project_receipt_without_base_or_legacy_profile(self):
        from stage_runner import write_json

        self.register_standalone_repository(('frontend_image',))
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        marker = self.setup_item(1, application='web')

        def publish_fixture(attempt_id, phase, deadline, cwd, output, prompt, argv, **_):
            request = json.loads(Path(argv[-3]).read_text(encoding='utf-8'))
            tag = request['expected_image_tag']
            self.assertEqual(self.action('authorize_publish', marker, attempt_id=attempt_id, image=tag)['status'],
                             'deployment_authorized')
            self.assertEqual(request['applications']['web']['path'], '.')
            write_json(Path(argv[-1]), {'status': 'published', 'image': tag, 'versions': {'web': self.sha},
                                      'remote_versions': {'web': self.sha}, 'base_image': None,
                                      'digest': FrontendPublisherTests.digest,
                                      'config_digest': FrontendPublisherTests.config_digest})
            return {'attempt_id': attempt_id, 'phase': phase, 'outcome': 'success', 'stop_confirmed': True,
                    'stop_evidence': {'owned_processes_active_after_stop': 0}}

        with patch('frontend_release_runner.run_stage', side_effect=publish_fixture) as launch:
            result = run_frontend_release(marker, self.database, self.config_path, self.root)
        launch.assert_called_once()
        self.assertEqual((result['status'], result['outcome']), ('attempt_finished', 'success'), result)

    def test_runner_exchanges_project_push_and_deployment_receipts_with_real_ledger(self):
        self.register_standalone_repository(('frontend_image', 'frontend_image_push', 'frontend_deploy'))
        self.config['runtime'].update(project_release_mode='project',
                                      project_publish_executor=[sys.executable, 'fixture-push'],
                                      project_deploy_executor=[sys.executable, 'fixture-deploy'])
        self.config['development']['backend_bundle']['services']['smart-geo']['deployment']['enabled'] = False
        release = self.config['development']['frontend_bundle']['deployment']
        release['project_release'] = {'id': 'fixture/gitops/app'}
        self.config_path.write_text(encode(self.config), encoding='utf-8')
        marker = self.setup_item(1, application='web')
        actions = []
        config_digest = FrontendPublisherTests.config_digest
        digest = FrontendPublisherTests.digest

        def provider(entry, payload, output, **kwargs):
            action, operation = payload['action'], payload['operation']
            previously_applied = (operation, 'apply') in actions
            actions.append((operation, action))
            state = 'ready' if action == 'apply' or previously_applied else 'absent'
            return {'operation_id': payload['operation_id'], 'target_id': payload['target']['id'],
                    'image': payload['image'], 'state': state, 'digest': digest, 'config_digest': config_digest,
                    'evidence': {'synced': True}}

        def create_archive(request, folder, image, evidence):
            archive = folder / 'verified-image.tar'
            archive.write_bytes(b'verified input from the image builder fixture')
            return archive, config_digest

        def launch(attempt_id, phase, deadline, cwd, output, prompt, argv, **kwargs):
            request = json.loads(Path(argv[-3]).read_text(encoding='utf-8'))
            receipt = publish(request, Path(argv[-1]))
            self.assertEqual(receipt['deployment']['target_id'], 'fixture/gitops/app')
            return {'attempt_id': attempt_id, 'phase': phase, 'outcome': 'success', 'stop_confirmed': True,
                    'stop_evidence': {'owned_processes_active_after_stop': 0}}

        with (patch('frontend_release_runner.run_stage', side_effect=launch),
              patch('frontend_release.synchronize_branch', return_value=self.sha),
              patch('frontend_release.project_frontend_archive', side_effect=create_archive),
              patch('frontend_release.remote_image', side_effect=AssertionError('legacy registry read')),
              patch('frontend_release.Kubernetes', side_effect=AssertionError('legacy cluster operation')),
              patch('project_publication.execute_entry', side_effect=provider)):
            result = run_frontend_release(marker, self.database, self.config_path, self.root)
        self.assertEqual((result['status'], result['outcome']), ('attempt_finished', 'success'), result)
        self.assertEqual(actions, [(operation, action) for operation in ('frontend_image_push', 'frontend_deploy')
                                   for action in ('probe', 'apply', 'probe')])

    def test_claim_filters_failed_e2e_and_blocks_direct_agent_attempt(self):
        marker = self.setup_item(1, validated=False)
        with transaction(self.database) as conn:
            item = conn.execute('SELECT * FROM work_items WHERE marker=?', (marker,)).fetchone()
            fields = {'item': {'instance': 'fixture', 'project_id': '1', 'kind': 'story', 'id': '1'},
                      'request_id': 'request-1', 'chat_id': 'chat-1', 'stage': 'frontend.deploy'}
            direct = attempt_start(Ledger(conn, self.config, datetime.now(timezone.utc)), item, fields,
                                   config_directory=self.config_path.parent)
        self.assertEqual(direct['status'], 'deployment_worker_required')
        with patch('frontend_release_runner.run_stage') as run:
            result = run_frontend_release(marker, self.database, self.config_path, self.root)
        run.assert_not_called()
        self.assertEqual(result['status'], 'attempt_finished')
        self.assertEqual((result['outcome'], result['disposition']), ('skipped', 'close'))

    def test_post_merge_terminal_e2e_failure_still_claims_frontend_deployment(self):
        marker = self.setup_item(1, validated=False, post_merge=True)
        claimed = self.action('claim', marker)
        self.assertEqual(claimed['status'], 'deployment_claimed', claimed)
        self.assertIsNone(claimed['blocked'])
        self.assertEqual(claimed['frontend_request']['applications']['shell-hub']['sha'], self.sha)

    def test_runner_records_harbor_receipt_and_unlocks_repository(self):
        marker = self.setup_item(1)
        other = self.setup_item(2)

        def execute(attempt_id, phase, deadline, cwd, output, prompt, argv, **_):
            self.assertEqual(self.action('claim', other)['status'], 'deployment_busy')
            request = json.loads(Path(argv[-3]).read_text(encoding='utf-8'))
            sha = request['applications']['shell-hub']['sha']
            self.assertEqual(sha, self.sha)
            receipt = {'status': 'published', 'image': tag_for(request),
                       'versions': {'shell-hub': sha}, 'remote_versions': {'shell-hub': sha},
                       'base_image': request['settings']['base_image'],
                       'config_digest': FrontendPublisherTests.config_digest, 'digest': FrontendPublisherTests.digest}
            Path(argv[-1]).write_text(encode(receipt), encoding='utf-8')
            return {'attempt_id': attempt_id, 'phase': phase, 'outcome': 'success', 'stop_confirmed': True,
                    'stop_evidence': {'owned_processes_active_after_stop': 0}}

        self.assertEqual(self.action('peek', marker)['stage'], 'frontend.deploy')
        with patch('frontend_release_runner.run_stage', side_effect=execute):
            result = run_frontend_release(marker, self.database, self.config_path, self.root)
        self.assertEqual(result['status'], 'attempt_finished')
        self.assertEqual(self.action('claim', other)['status'], 'deployment_claimed')
