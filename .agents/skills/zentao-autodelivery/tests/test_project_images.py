"""Test the project image handoff with a real saved-image archive fixture."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from project_image import REVISION_LABEL, VERSIONS_LABEL, archive_digest, build_project_archive


IMAGE = 'registry.example/project/test:zt-approved'
VERSION = 'a' * 40
VERSIONS = {'web': VERSION}
PLATFORM = 'linux/amd64'


def write_archive(path, *, versions=VERSIONS, revision=VERSION, tags=(IMAGE,), extra=()):
    config = {'os': 'linux', 'architecture': 'amd64', 'config': {'Labels': {
        VERSIONS_LABEL: json.dumps(versions), REVISION_LABEL: revision,
    }}}
    manifest = [{'Config': 'config.json', 'RepoTags': list(tags), 'Layers': ['image/layer.tar']}]
    payload = json.dumps(config).encode()
    with tarfile.open(path, 'w:') as tar:
        for name, data in [('config.json', payload), ('manifest.json', json.dumps(manifest).encode()),
                           ('image/layer.tar', b'test data'), *extra]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, BytesIO(data))
    return 'sha256:' + sha256(payload).hexdigest()


class ProjectImageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.archive = self.root / 'archive.tar'

    def test_verified_archive_excludes_alternate_tag_metadata(self):
        digest = write_archive(self.archive, extra=[('index.json', b'other image')])
        sanitized = self.root / 'verified.tar'
        self.assertEqual(archive_digest(self.archive, IMAGE, PLATFORM, VERSIONS, revision=VERSION,
                                        verified_output=sanitized), digest)
        with tarfile.open(sanitized, 'r:') as tar:
            self.assertEqual(set(tar.getnames()), {'manifest.json', 'config.json', 'image/layer.tar'})

    def test_rejects_extra_tag_bad_commit_and_unsafe_paths(self):
        for kwargs, reason in [({'tags': (IMAGE, 'registry.example/project/another:latest')}, 'approved tag'),
                               ({'versions': {'web': 'b' * 40}}, 'source versions'),
                               ({'revision': 'b' * 40}, 'source versions'),
                               ({'extra': [('../danger', b'outside')]}, 'relative file path')]:
            with self.subTest(kwargs=kwargs):
                write_archive(self.archive, **kwargs)
                with self.assertRaisesRegex(ValueError, reason):
                    archive_digest(self.archive, IMAGE, PLATFORM, VERSIONS, revision=VERSION)

    def test_archive_handoff_requires_current_attempt_and_verified_platform(self):
        request = {'attempt_id': 'active', 'platform': PLATFORM, 'image_tag': IMAGE, 'versions': VERSIONS}

        evidence = self.root / 'attempt-evidence'

        def execute(_, data, output, *, timeout, evidence_directory):
            self.assertEqual(data['output_directory'], str(output))
            self.assertGreater(timeout, 0)
            self.assertEqual(evidence_directory, evidence)
            write_archive(output / 'product.tar')
            return {'attempt_id': 'active', 'versions': VERSIONS, 'platform': PLATFORM, 'archive': 'product.tar'}

        with patch('project_delivery.execute_entry', side_effect=execute):
            loaded, digest = build_project_archive({'test': True}, request, self.root / 'first', timeout=30,
                                                 evidence_directory=evidence)
            self.assertEqual(digest, archive_digest(loaded, IMAGE, PLATFORM, VERSIONS))
        with patch('project_delivery.execute_entry', return_value={'attempt_id': 'stale'}):
            with self.assertRaisesRegex(ValueError, 'active attempt'):
                build_project_archive({'test': True}, request, self.root / 'second', timeout=30)
