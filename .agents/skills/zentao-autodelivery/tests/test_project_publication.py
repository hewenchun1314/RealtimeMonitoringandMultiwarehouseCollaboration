import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))


class ProjectPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.journal = self.root / 'receipt.json'
        self.image = 'registry.example/app:zt-123'
        self.digest = 'sha256:' + 'a' * 64
        self.configuration = 'sha256:' + 'b' * 64
        self.events = []
        self.pushed = False
        self.deployed = False
        self.interrupt_deployment = False
        self.request = {
            'attempt_id': 'attempt1', 'marker': 'worker-item', 'project_push_entry': {'kind': 'frontend_image_push'},
            'project_deploy_entry': {'kind': 'frontend_deploy'},
            'project_target': {'id': 'test/widget', 'options': {'workflow': 'rollout'}},
        }

    def build(self, directory):
        self.events.append('build')
        archive = directory / 'verified-image.tar'
        archive.write_bytes(b'already verified fixture')
        return archive, self.configuration

    def entry(self, entry, payload, output, **kwargs):
        operation, action = payload['operation'], payload['action']
        self.events.append((operation, action))
        push = operation == 'frontend_image_push'
        if action == 'apply' and push:
            self.assertEqual(Path(payload['archive']).read_bytes(), b'already verified fixture')
            self.pushed = True
        if action == 'apply' and not push:
            self.assertTrue(self.pushed)
            self.deployed = True
            if self.interrupt_deployment:
                self.interrupt_deployment = False
                raise ValueError('project runner was interrupted')
        ready = self.pushed if push else self.deployed
        return {'operation_id': payload['operation_id'], 'target_id': payload['target']['id'],
                'state': 'ready' if ready else 'absent', 'image': payload['image'],
                'digest': self.digest, 'config_digest': self.configuration,
                'evidence': {'verified': 'live rollout'}}

    def run_release(self, authorization=None, recheck=0):
        from project_publication import run_publication

        with (patch('project_publication.execute_entry', side_effect=self.entry),
              patch('project_publication.authorize_publish', side_effect=authorization),
              patch('project_publication.RECHECK_SECONDS', recheck),
              patch('project_publication.sleep'),
              patch('project_publication.remaining_build_time', return_value=90)):
            return run_publication(self.request, self.journal, image=self.image, versions={'web': 'c' * 40},
                                   platform='linux/amd64', build=self.build)

    def test_resume_probes_completed_deployment_without_rebuilding_or_reapplying(self):
        self.interrupt_deployment = True
        with self.assertRaisesRegex(ValueError, 'interrupted'):
            self.run_release()
        saved = json.loads(self.journal.read_text(encoding='utf-8'))
        self.assertEqual(saved['publication']['digest'], self.digest)
        self.request['attempt_id'] = 'attempt2'
        result = self.run_release()
        self.assertEqual(result['deployment']['image'], 'registry.example/app@' + self.digest)
        self.assertEqual(self.events.count('build'), 1)
        self.assertEqual(self.events.count(('frontend_image_push', 'apply')), 1)
        self.assertEqual(self.events.count(('frontend_deploy', 'apply')), 1)

    def test_current_authorization_is_checked_before_each_external_mutation(self):
        def authorization(*args):
            if self.pushed:
                raise ValueError('deployment permission revoked')

        with self.assertRaisesRegex(ValueError, 'permission revoked'):
            self.run_release(authorization)
        self.assertTrue(self.pushed)
        self.assertFalse(self.deployed)

    def test_push_only_target_does_not_execute_a_deployment_entry(self):
        self.request.update(project_target=None)
        self.request.pop('project_deploy_entry')
        result = self.run_release()
        self.assertEqual(result['status'], 'published')
        self.assertNotIn('deployment', result)

    def test_rejects_result_for_a_different_target(self):
        original = self.entry
        self.entry = lambda *args, **kwargs: {**original(*args, **kwargs), 'target_id': 'another/project'}
        with self.assertRaisesRegex(ValueError, 'different'):
            self.run_release()
        self.assertFalse(self.pushed)

    def test_pending_registry_operation_does_not_repeat_the_write(self):
        original = self.entry
        self.entry = lambda *args, **kwargs: {**original(*args, **kwargs), 'state': 'pending'}
        with self.assertRaisesRegex(ValueError, 'pending'):
            self.run_release()
        self.assertEqual(self.events, ['build', ('frontend_image_push', 'probe')])

    def test_changed_remote_tag_blocks_deployment_after_a_retry(self):
        self.interrupt_deployment = True
        with self.assertRaisesRegex(ValueError, 'interrupted'):
            self.run_release()
        self.digest = 'sha256:' + 'd' * 64
        with self.assertRaisesRegex(ValueError, 'recorded registry result'):
            self.run_release()
        self.assertEqual(self.events.count(('frontend_deploy', 'apply')), 1)

    def test_pending_rollout_is_probed_until_ready_without_another_apply(self):
        original = self.entry
        observed_pending = False

        def entry(driver, payload, output, **kwargs):
            nonlocal observed_pending
            result = original(driver, payload, output, **kwargs)
            if (payload['operation'] == 'frontend_deploy' and payload['action'] == 'probe'
                    and self.deployed and not observed_pending):
                observed_pending = True
                return {**result, 'state': 'pending'}
            return result

        self.entry = entry
        outcome = self.run_release(recheck=30)
        self.assertTrue(observed_pending)
        self.assertEqual(outcome['deployment']['status'], 'deployed')
        self.assertEqual(self.events.count(('frontend_deploy', 'apply')), 1)

    def test_verified_deployment_drift_does_not_reapply_the_old_image(self):
        self.run_release()
        self.deployed = False
        with self.assertRaisesRegex(ValueError, 'Previously verified deployment'):
            self.run_release()
        self.assertEqual(self.events.count(('frontend_deploy', 'apply')), 1)

    def test_interrupted_write_followed_by_drift_does_not_reapply(self):
        self.interrupt_deployment = True
        with self.assertRaisesRegex(ValueError, 'interrupted'):
            self.run_release()
        self.deployed = False
        with self.assertRaisesRegex(ValueError, 'Previous deployment write remains unconfirmed'):
            self.run_release()
        self.assertEqual(self.events.count(('frontend_deploy', 'apply')), 1)

    def test_journal_redirect_is_rejected_before_any_writes(self):
        redirect = self.root / 'redirect'
        destination = self.root / 'different-work-item'
        destination.mkdir()
        if os.name == 'nt':
            process = subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(redirect), str(destination)],
                                     capture_output=True, check=False)
            if process.returncode:
                self.skipTest('Windows junction creation unavailable')
            self.addCleanup(redirect.rmdir)
        else:
            redirect.symlink_to(destination, target_is_directory=True)
        self.journal = redirect / 'receipt.json'
        with self.assertRaisesRegex(ValueError, 'redirect'):
            self.run_release()
        self.assertEqual(self.events, [])
        self.assertEqual(list(destination.iterdir()), [])
