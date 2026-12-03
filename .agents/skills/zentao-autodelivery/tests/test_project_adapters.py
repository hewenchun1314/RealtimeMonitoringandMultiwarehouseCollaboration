import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


PROJECT = Path(__file__).resolve().parents[4]


class ProjectAdapterTests(unittest.TestCase):
    @unittest.skipUnless((PROJECT / 'aggregation-platform-4/scripts/zentao-e2e.cjs').is_file()
                         and shutil.which('node'), 'Requires the aggregation-platform adapter checkout and Node')
    def test_hnf_frontend_profile_uses_work_item_gateway(self):
        with TemporaryDirectory() as temporary:
            request, result = (Path(temporary) / name for name in ('request.json', 'result.json'))
            request.write_text(json.dumps({'operation': 'frontend_e2e', 'versions': {'sso': 'a' * 40},
                                           'gateway': 'http://127.0.0.1:18081/'}), encoding='utf-8')
            subprocess.run(['node', str(PROJECT / 'aggregation-platform-4/scripts/zentao-e2e.cjs'),
                            '--request', str(request), '--result', str(result)], capture_output=True, check=True)
            profile = json.loads(result.read_text(encoding='utf-8'))
        self.assertEqual(profile['start_command'][-1], '--gateway=http://127.0.0.1:18081/')
        self.assertEqual(profile['application_ports'], {'sso': 5150})
        self.assertEqual(profile['diagnostic_prefixes'], ['/tet/'])
        self.assertNotIn('username', profile['login'])

    @unittest.skipUnless((PROJECT / 'srv-workspace/smart-geo/scripts/zentao-image.py').is_file(),
                         'Requires the Smart-Geo adapter checkout')
    def test_smart_geo_requires_its_pinned_reactor_dependencies(self):
        with TemporaryDirectory() as temporary:
            request, result = (Path(temporary) / name for name in ('request.json', 'result.json'))
            request.write_text(json.dumps({'operation': 'backend_image', 'service': 'smart-geo',
                                           'dependencies': {}}), encoding='utf-8')
            process = subprocess.run([sys.executable, str(PROJECT / 'srv-workspace/smart-geo/scripts/zentao-image.py'),
                                      '--request', str(request), '--result', str(result)], capture_output=True)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn(b'Reactor', process.stderr)
