import importlib.util
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


PROJECT = Path(__file__).resolve().parents[4]
DRIVER = PROJECT / 'aggregation-platform-4/scripts/zentao-publication.py'
SMART_GEO = PROJECT / 'srv-workspace/smart-geo/scripts/zentao-publication.py'
REPO = 'registry.example/project/web'
TAG = REPO + ':zt-test'
DIGEST = 'sha256:' + 'a' * 64
CONFIG = 'sha256:' + 'b' * 64
REFERENCE = REPO + '@' + DIGEST
TARGET = {'id': 'hnf-test', 'options': {
    'kube_server': 'https://rancher.example/k8s/clusters/example', 'kube_context': 'hnf',
    'namespace': 'test', 'deployment': 'web', 'container': 'web',
}}


@unittest.skipUnless(DRIVER.is_file(), 'Requires the aggregation-platform adapter checkout')
class HnfPublicationDriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('hnf_publication', DRIVER)
        cls.driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.driver)

    def test_harbor_probe_does_not_mutate_and_treats_auth_errors_as_errors(self):
        request = {'operation': 'frontend_image_push', 'action': 'probe', 'operation_id': 'test-op',
                   'image': TAG, 'platform': 'linux/amd64', 'config_digest': CONFIG,
                   'target': {'id': REPO, 'repository': REPO}}
        with patch.object(self.driver, 'run') as run:
            run.return_value = SimpleNamespace(returncode=1, stderr='manifest unknown', stdout='')
            self.assertEqual(self.driver.dispatch(request)['state'], 'absent')
            self.assertEqual(run.call_args.args[:4], ('docker', 'buildx', 'imagetools', 'inspect'))
            run.return_value.stderr = f'ERROR: {TAG}: not found'
            self.assertEqual(self.driver.dispatch(request)['state'], 'absent')
            run.return_value.stderr = '401 unauthorized: manifest unknown for current credentials'
            with self.assertRaisesRegex(ValueError, 'observe'):
                self.driver.dispatch(request)

    def test_harbor_refuses_to_overwrite_an_existing_tag_with_different_config(self):
        request = {'operation': 'backend_image_push', 'action': 'apply', 'operation_id': 'test-op',
                   'image': TAG, 'platform': 'linux/amd64', 'config_digest': CONFIG,
                   'target': {'id': REPO, 'repository': REPO}}
        with patch.object(self.driver, 'inspect_remote', return_value={'digest': DIGEST, 'config_digest': DIGEST}), \
                patch.object(self.driver, 'run') as command:
            with self.assertRaisesRegex(ValueError, 'different'):
                self.driver.dispatch(request)
            command.assert_not_called()

    def test_harbor_rechecks_the_tag_after_loading_before_push(self):
        request = {'operation': 'backend_image_push', 'action': 'apply', 'operation_id': 'test-op',
                   'image': TAG, 'platform': 'linux/amd64', 'config_digest': CONFIG,
                   'target': {'id': REPO, 'repository': REPO}}
        with TemporaryDirectory() as temporary:
            archive = Path(temporary) / 'image.tar'
            archive.touch()
            request['archive'] = str(archive)
            with patch.object(self.driver, 'inspect_remote', side_effect=[None, {
                'digest': DIGEST, 'config_digest': DIGEST,
            }]) as remote, patch.object(self.driver, 'run') as command:
                command.return_value = SimpleNamespace(stdout=json.dumps([{
                    'Id': CONFIG, 'Os': 'linux', 'Architecture': 'amd64',
                }]))
                with self.assertRaisesRegex(ValueError, 'different'):
                    self.driver.dispatch(request)
            self.assertEqual(remote.call_count, 2)
            self.assertEqual([invocation.args[:2] for invocation in command.call_args_list],
                             [('docker', 'load'), ('docker', 'image')])

    def test_rancher_apply_uses_atomic_uid_and_previous_image_tests(self):
        request = {'operation': 'frontend_deploy', 'action': 'apply', 'operation_id': 'test-op',
                   'image': REFERENCE, 'digest': DIGEST, 'target': TARGET,
                   'expected_previous_image': REPO + ':old'}
        deployment = {'metadata': {'uid': 'deployment-uid'}, 'spec': {'template': {'spec': {'containers': [
            {'name': 'web', 'image': REPO + ':old'},
        ]}}}}
        with patch.dict('os.environ', {'KUBECONFIG': 'scoped-kubeconfig'}), \
                patch.object(self.driver, 'run') as command:
            command.side_effect = [SimpleNamespace(stdout=json.dumps(deployment)), SimpleNamespace(stdout='')]
            reply = self.driver.dispatch(request)
        self.assertEqual(reply['state'], 'pending')
        args = command.call_args.args
        self.assertIn('https://rancher.example/k8s/clusters/example', args)
        patch_body = json.loads(args[args.index('-p') + 1])
        self.assertEqual(patch_body[0], {'op': 'test', 'path': '/metadata/uid', 'value': 'deployment-uid'})
        self.assertEqual(patch_body[-2]['value'], REPO + ':old')
        self.assertEqual(patch_body[-1]['value'], REFERENCE)

    def test_rollout_probe_counts_only_ready_pods_owned_by_the_expected_revision(self):
        request = {'operation': 'backend_deploy', 'action': 'probe', 'operation_id': 'test-op',
                   'image': REFERENCE, 'digest': DIGEST, 'target': TARGET}
        controller = lambda kind, uid: [{'kind': kind, 'uid': uid, 'controller': True}]
        template = {'spec': {'containers': [{'name': 'web', 'image': REFERENCE}]}}
        deployment = {'metadata': {'uid': 'deployment-uid', 'generation': 2,
                                  'annotations': {'deployment.kubernetes.io/revision': '4'}},
                      'spec': {'template': template, 'replicas': 1},
                      'status': {'observedGeneration': 2, 'updatedReplicas': 1, 'readyReplicas': 1,
                                 'availableReplicas': 1, 'replicas': 1}}
        replica = {'metadata': {'uid': 'replica-uid', 'ownerReferences': controller('Deployment', 'deployment-uid'),
                                'annotations': {'deployment.kubernetes.io/revision': '4'}},
                   'spec': {'template': template}}
        pod = {'metadata': {'name': 'web-1', 'ownerReferences': controller('ReplicaSet', 'replica-uid')},
               'status': {'containerStatuses': [{'name': 'web', 'ready': True, 'imageID': REFERENCE}],
                          'conditions': [{'type': 'Ready', 'status': 'True'}]}}
        def process(value):
            return SimpleNamespace(stdout=json.dumps(value))
        with patch.dict('os.environ', {'KUBECONFIG': 'scoped-kubeconfig'}), \
                patch.object(self.driver, 'run') as command:
            command.side_effect = list(map(process, (deployment, {'items': [replica]}, {'items': [pod]}, deployment)))
            reply = self.driver.dispatch(request)
            self.assertEqual(reply['evidence']['pods'], ['web-1'])
            pod['status']['conditions'][0]['status'] = 'False'
            command.side_effect = list(map(process, (deployment, {'items': [replica]}, {'items': [pod]}, deployment)))
            self.assertEqual(self.driver.dispatch(request)['state'], 'pending')
            pod['status']['conditions'][0]['status'] = 'True'
            pod['status']['containerStatuses'][0]['imageID'] = REPO + '@' + CONFIG
            command.side_effect = list(map(process, (deployment, {'items': [replica]}, {'items': [pod]})))
            self.assertEqual(self.driver.dispatch(request)['state'], 'pending')
            deployment['status']['availableReplicas'] = 0
            command.side_effect = [process(deployment), process({'items': [replica]}), process({'items': [pod]})]
            command.reset_mock()
            self.assertEqual(self.driver.dispatch(request)['state'], 'pending')
            command.assert_called_once()

    def test_service_health_connection_is_closed_and_requires_up(self):
        connect = Mock(spec=['request', 'getresponse', 'close'])
        connect.getresponse.return_value = SimpleNamespace(status=200, read=BytesIO(b'{"status":"UP"}').read)
        with patch.object(self.driver, 'HTTPConnection', return_value=connect):
            self.assertTrue(self.driver.healthy('http://service.example/actuator/health'))
            connect.request.assert_called_once_with('GET', '/actuator/health', headers={'Accept': 'application/json'})
            connect.close.assert_called_once()

    def test_rancher_baseline_reuses_an_immutable_repository_reference(self):
        request = {'operation': 'frontend_deploy', 'action': 'baseline', 'operation_id': 'test-op',
                   'image': REFERENCE, 'target': TARGET}
        deployment = {'metadata': {'uid': 'deployment-uid'}, 'spec': {'template': {'spec': {'containers': [
            {'name': 'web', 'image': REFERENCE},
        ]}}}}
        with patch.dict('os.environ', {'KUBECONFIG': 'scoped-kubeconfig'}), \
                patch.object(self.driver, 'run', return_value=SimpleNamespace(stdout=json.dumps(deployment))) as command:
            reply = self.driver.dispatch(request)
        self.assertEqual(reply['base_image'], REFERENCE)
        self.assertEqual(reply['expected_previous_image'], REFERENCE)
        self.assertEqual(reply['deployment_uid'], 'deployment-uid')
        command.assert_called_once()

    @unittest.skipUnless(SMART_GEO.is_file(), 'Requires the Smart-Geo adapter checkout')
    def test_smart_geo_deploy_requires_the_project_health_endpoint(self):
        with TemporaryDirectory() as temporary:
            request, result = (Path(temporary) / name for name in ('request.json', 'result.json'))
            request.write_text(json.dumps({'operation': 'backend_deploy', 'action': 'probe',
                                           'target': {'id': 'example', 'options': {}},
                                           'tool_roots': {'publication-driver': str(DRIVER.parent)}}), encoding='utf-8')
            completed = subprocess.run([sys.executable, '-B', str(SMART_GEO), '--request', str(request),
                                        '--result', str(result)], capture_output=True, text=True, timeout=15)
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn('health_url', completed.stderr)
            self.assertFalse(result.exists())
