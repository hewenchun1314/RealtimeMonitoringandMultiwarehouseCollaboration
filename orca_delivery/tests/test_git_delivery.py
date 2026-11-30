import subprocess
import tempfile
import unittest
from pathlib import Path

from orca_delivery.git_delivery import merge, prepare, verify_candidate


class GitDeliveryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        self.git(self.source, 'init', '-b', 'pilot')
        self.git(self.source, 'config', 'user.name', 'Orca Test')
        self.git(self.source, 'config', 'user.email', 'orca@example.invalid')
        for name in ('allowed', 'protected'):
            (self.source / name).write_text('initial\n', encoding='utf-8')
        self.git(self.source, 'add', '.')
        self.git(self.source, 'commit', '-m', 'base')
        self.entry = {'key': 'frontend:test', 'path': str(self.source), 'branch': 'pilot',
                      'business_branch': 'AI-development', 'scope': 'frontend', 'guides': []}
        self.state = self.root / 'state'

    def git(self, cwd, *args):
        result = subprocess.run(['git', '-C', str(cwd), *args], capture_output=True,
                                text=True, encoding='utf-8', check=True)
        return result.stdout.strip()

    def candidate(self, record, name):
        worktree = Path(record['worktree'])
        (worktree / name).write_text('changed\n', encoding='utf-8')
        self.git(worktree, 'add', name)
        self.git(worktree, 'commit', '-m', 'candidate')
        return self.git(worktree, 'rev-parse', 'HEAD')

    def test_merge_and_replay_use_configured_pilot_branch(self):
        record = prepare(self.state, self.entry, 'bug:20')
        sha = self.candidate(record, 'allowed')
        self.assertEqual(verify_candidate(record, sha, ['allowed']), sha)
        self.assertEqual(merge(record, sha, ['allowed']), sha)
        self.assertEqual(self.git(self.source, 'rev-parse', 'refs/heads/pilot'), sha)
        self.assertEqual(prepare(self.state, self.entry, 'bug:20')['base'], record['base'])
        self.assertEqual(merge(record, sha, ['allowed']), sha)

    def test_rejects_file_outside_approved_scope(self):
        record = prepare(self.state, self.entry, 'bug:21')
        sha = self.candidate(record, 'protected')
        with self.assertRaisesRegex(ValueError, 'outside'):
            merge(record, sha, ['allowed'])
        self.assertEqual(self.git(self.source, 'rev-parse', 'HEAD'), record['base'])

    def test_rejects_diverged_target_and_preserves_existing_changes(self):
        record = prepare(self.state, self.entry, 'story:25')
        sha = self.candidate(record, 'allowed')
        (self.source / 'protected').write_text('local work\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'dirty'):
            merge(record, sha, ['allowed'])
        unrelated = self.candidate({'worktree': str(self.source)}, 'protected')
        with self.assertRaisesRegex(ValueError, 'moved'):
            merge(record, sha, ['allowed'])
        self.assertEqual(self.git(self.source, 'rev-parse', 'HEAD'), unrelated)


if __name__ == '__main__':
    unittest.main()
