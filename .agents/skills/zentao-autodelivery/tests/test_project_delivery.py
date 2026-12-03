import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))


class ProjectDeliveryTests(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args], text=True).strip()

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / 'web'
        self.repo.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        (self.repo / 'AGENTS.md').write_text('```zentao-delivery\n'
                                          '{"frontend_e2e":["python","entry.py"]}\n```\n', encoding='utf-8')
        (self.repo / 'entry.py').write_text(
            'import json, sys\nfrom pathlib import Path\n'
            'request = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))\n'
            'Path(sys.argv[4]).write_text(json.dumps({"operation":request["operation"]}))\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '--no-gpg-sign', '-qm', 'trusted project entry')
        self.sha = self.git('rev-parse', 'HEAD')
        self.launcher = self.root / 'test-launcher.py'
        self.launcher.write_text(
            'import json, os, subprocess, sys\nfrom pathlib import Path\n'
            'spec = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))\n'
            'assert "ZENTAO_TEST_RELEASE_SECRET" not in os.environ\n'
            'subprocess.run([sys.executable, *spec["argv"][1:]], cwd=spec["cwd"], check=True)\n', encoding='utf-8')
        self.config = {
            'workspaces': {'frontend': 'web'},
            'development': {'frontend_bundle': {'applications': {'web': {'repository': '.', 'branch': 'main'}}}},
            'runtime': {'project_delivery_mode': 'agents_v1', 'project_delivery_sources': {'frontend:web': self.sha},
                        'project_delivery_executor': [sys.executable, str(self.launcher)]},
        }

    def test_standalone_uses_authorized_git_content_instead_of_working_tree(self):
        from project_delivery import execute_entry, resolve_entry
        from unittest.mock import patch

        (self.repo / 'AGENTS.md').write_text('working tree edit', encoding='utf-8')
        (self.repo / 'entry.py').write_text('raise RuntimeError("untrusted edit")', encoding='utf-8')
        entry = resolve_entry(self.config, self.config, self.root, 'frontend_e2e', ['web'])
        self.assertEqual(entry['sha'], self.sha)
        self.assertEqual(entry['script'], 'entry.py')
        with patch.dict('os.environ', {'ZENTAO_TEST_RELEASE_SECRET': 'test-only'}):
            result = execute_entry(entry, {'operation': 'frontend_e2e'}, self.root / 'out', timeout=15)
        self.assertEqual(result, {'operation': 'frontend_e2e'})

    def test_revoked_entry_stays_blocked_after_mode_rollback(self):
        from project_delivery import resolve_entry

        current = {**self.config, 'runtime': {**self.config['runtime'], 'project_delivery_mode': 'legacy'}}
        self.assertEqual(resolve_entry(self.config, current, self.root, 'frontend_e2e', ['web'])['sha'], self.sha)
        current['runtime']['project_delivery_sources'] = {}
        with self.assertRaisesRegex(ValueError, 'authorization'):
            resolve_entry(self.config, current, self.root, 'frontend_e2e', ['web'])

    def test_rejects_duplicate_entry_and_path_escape(self):
        from project_delivery import parse_entry

        for declaration in ('{"frontend_e2e":["python","../entry.py"]}',
                            '{"frontend_e2e":["node","a.js"],"frontend_e2e":["python","a.py"]}'):
            with self.subTest(declaration=declaration), self.assertRaises(ValueError):
                parse_entry(f'```zentao-delivery\n{declaration}\n```\n', 'frontend_e2e')

    def test_requires_explicit_executor(self):
        from project_delivery import validate_project_delivery

        del self.config['runtime']['project_delivery_executor']
        with self.assertRaisesRegex(ValueError, 'executor'):
            validate_project_delivery(self.config)

    def test_publication_executor_receives_exact_read_or_write_scope(self):
        from project_delivery import execute_entry, resolve_entry

        (self.repo / 'AGENTS.md').write_text('```zentao-delivery\n'
                                          '{"frontend_image_push":["python","entry.py"]}\n```\n', encoding='utf-8')
        self.git('add', 'AGENTS.md')
        self.git('commit', '--no-gpg-sign', '-qm', 'trusted publication entry')
        self.config['runtime'].update(project_release_mode='project',
                                      project_delivery_sources={'frontend:web': self.git('rev-parse', 'HEAD')})
        publisher = self.root / 'test-publisher.py'
        publisher.write_text('import json, sys\nfrom pathlib import Path\n'
                             'spec=json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))\n'
                             'Path(spec["argv"][5]).write_text(json.dumps(spec["authorization"]))\n', encoding='utf-8')
        self.config['runtime']['project_publish_executor'] = [sys.executable, str(publisher)]
        entry = resolve_entry(self.config, self.config, self.root, 'frontend_image_push', ['web'])
        approved = {'action': 'probe', 'target': {'id': 'registry.example/my/app'},
                    'operation_id': 'known', 'image': 'registry.example/my/app:zt-123'}
        result = execute_entry(entry, {**approved, 'operation': 'frontend_image_push'}, self.root / 'out', timeout=20)
        self.assertEqual(result, approved)

    def test_container_requires_separate_build_engine_and_keeps_e2e_off_network(self):
        from project_delivery_container import sandbox_options

        image = 'sha256:' + 'a' * 64
        arguments = sandbox_options(image, 'frontend_e2e', 'example-build-network', 'tcp://builder:2375')
        self.assertEqual(arguments[arguments.index('--network') + 1], 'none')
        self.assertNotIn('DOCKER_HOST=tcp://builder:2375', arguments)
        with self.assertRaisesRegex(ValueError, 'dedicated build engine'):
            sandbox_options(image, 'backend_image', 'none', None)
        arguments = sandbox_options(image, 'backend_image', 'example-build-network', 'tcp://builder:2375')
        self.assertIn('DOCKER_HOST=tcp://builder:2375', arguments)
        self.assertIn('--read-only', arguments)

    @unittest.skipUnless(os.getenv('ZENTAO_TEST_PROJECT_RUNNER_IMAGE'), 'Requires an isolated runner image')
    def test_authorized_entry_can_run_in_read_only_container(self):
        from project_delivery import execute_entry, resolve_entry

        runner = Path(__file__).resolve().parents[1] / 'scripts' / 'project_delivery_container.py'
        self.config['runtime']['project_delivery_executor'] = [
            sys.executable, str(runner), '--image', os.environ['ZENTAO_TEST_PROJECT_RUNNER_IMAGE'],
        ]
        entry = resolve_entry(self.config, self.config, self.root, 'frontend_e2e', ['web'])
        result = execute_entry(entry, {'operation': 'frontend_e2e'}, self.root / 'out', timeout=60)
        self.assertEqual(result, {'operation': 'frontend_e2e'})
