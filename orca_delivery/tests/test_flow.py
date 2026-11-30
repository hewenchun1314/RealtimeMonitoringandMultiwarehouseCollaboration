import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from orca_delivery.run import Flow


class FlowTests(unittest.TestCase):
    def test_claim_is_idempotent_and_obeys_project_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            project = SimpleNamespace(
                state_dir=Path(directory),
                config={'development': {'max_concurrent_items': 2}},
                profile={'deploy': False},
                list_candidates=lambda: [
                    {'kind': 'bug', 'item_id': str(n), 'title': f'Bug {n}'} for n in range(1, 4)
                ],
            )
            flow = Flow(project)
            self.assertEqual(flow.scan(), ['bug-1', 'bug-2'])
            self.assertEqual(flow.scan(), ['bug-1', 'bug-2'])
            self.assertFalse((Path(directory) / 'bug-3' / 'receipt.json').exists())

    def test_failed_review_leaves_only_writeback_eligible(self):
        with tempfile.TemporaryDirectory() as directory:
            project = SimpleNamespace(
                state_dir=Path(directory),
                config={'development': {'max_concurrent_items': 1}},
                profile={'deploy': False},
                list_candidates=lambda: [{'kind': 'bug', 'item_id': '1', 'title': 'Bug 1'}],
            )
            flow = Flow(project)
            flow.scan()
            flow.record('bug-1', 'review', {'outcome': 'blocked', 'summary': '材料缺失'})
            self.assertEqual(flow.read('bug-1')['stage'], 'writeback')
            self.assertEqual(flow.read('bug-1')['outcome'], 'blocked')
            with self.assertRaises(ValueError):
                flow.record('bug-1', 'design', {'outcome': 'passed', 'summary': 'no review'})

    def test_writeback_only_after_verified_test_and_actual_merge(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / 'isolated'
            repo.mkdir()

            def git(cwd, *args):
                return subprocess.check_output(['git', '-C', str(cwd), *args], text=True).strip()

            git(repo, 'init', '-b', 'pilot')
            git(repo, 'config', 'user.name', 'Pilot Test')
            git(repo, 'config', 'user.email', 'pilot@example.invalid')
            (repo / 'app.txt').write_text('baseline', encoding='utf-8')
            git(repo, 'add', 'app.txt')
            git(repo, 'commit', '-m', 'baseline')
            repo_key = 'frontend:sso'
            item = {'kind': 'bug', 'item_id': '1', 'title': 'Bug 1', 'instance': 'http://local.test'}
            writes = []

            def writeback(actual_item, operation, body, *, send):
                self.assertEqual(actual_item, item)
                self.assertIn(f'[{operation}]', body)
                writes.append(send)
                return {'action_id': 1} if send else None

            project = SimpleNamespace(
                state_dir=root / 'state',
                config={'development': {'max_concurrent_items': 2, 'max_retries_per_step': 3,
                                        'allowed_requirement_types': ['frontend_only']}},
                profile={'repositories': {repo_key: {}}, 'verification': {
                    repo_key: [sys.executable, '-c', "from pathlib import Path; assert Path('app.txt').read_text() == 'fixed'"]}},
                list_candidates=lambda: [item], read_candidate=lambda kind, identity: item, writeback=writeback,
                repo=lambda key: {'key': key, 'path': str(repo), 'branch': 'pilot',
                                  'business_branch': 'AI-development', 'scope': 'frontend', 'guides': []},
            )
            flow = Flow(project)
            key = flow.scan()[0]
            with self.assertRaises(ValueError):
                flow.merge(key)
            flow.record(key, 'review', {'outcome': 'passed', 'summary': 'reproduced'})
            state = flow.record(key, 'design', {'outcome': 'passed', 'summary': 'scope',
                                                'repositories': {repo_key: ['app.txt']}, 'acceptance': ['fixed']})
            tree = Path(state['worktrees'][repo_key]['worktree'])
            (tree / 'app.txt').write_text('fixed', encoding='utf-8')
            git(tree, 'add', 'app.txt')
            git(tree, 'commit', '-m', 'fix')
            sha = git(tree, 'rev-parse', 'HEAD')
            flow.record(key, 'develop', {'outcome': 'passed', 'summary': 'fixed', 'repository': repo_key,
                                         'candidate': sha, 'commands': ['git commit']})
            check = {'outcome': 'passed', 'summary': 'verified', 'versions': {repo_key: sha}, 'commands': ['verify']}
            with self.assertRaises(ValueError):
                flow.record(key, 'test', check)
            self.assertEqual(flow.verify(key, repo_key)['exit_code'], 0)
            flow.record(key, 'test', check)
            self.assertEqual(flow.merge(key)['merged'], {repo_key: sha})
            self.assertEqual(git(repo, 'rev-parse', 'pilot'), sha)
            self.assertEqual(flow.writeback(key)['writeback']['receipt'], {'action_id': 1})
            self.assertEqual(flow.writeback(key)['stage'], 'done')
            self.assertEqual(writes, [False, True])

    def test_story_pins_remote_material_without_moving_project_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            upstream, checkout = root / 'upstream', root / 'requirements'
            upstream.mkdir()

            def git(cwd, *args):
                return subprocess.check_output(['git', '-C', str(cwd), *args], text=True).strip()

            git(upstream, 'init', '-b', 'review/dev')
            git(upstream, 'config', 'user.name', 'Pilot Test')
            git(upstream, 'config', 'user.email', 'pilot@example.invalid')
            intent = upstream / 'requirements/ZT-001/intent.md'
            intent.parent.mkdir(parents=True)
            intent.write_text('old material', encoding='utf-8')
            git(upstream, 'add', '.')
            git(upstream, 'commit', '-m', 'baseline')
            git(root, 'clone', str(upstream), str(checkout))
            original = git(checkout, 'rev-parse', 'HEAD')
            intent.write_text('review this version', encoding='utf-8')
            git(upstream, 'commit', '-am', 'update requirement')
            updated = git(upstream, 'rev-parse', 'HEAD')
            item = {'kind': 'story', 'item_id': '1', 'title': 'Story 1', 'materials': {'spec': '<p>ZT-001/</p>'}}
            project = SimpleNamespace(state_dir=root / 'state', config={'development': {'max_concurrent_items': 2}},
                                      profile={}, requirements=checkout, list_candidates=lambda: [item])
            flow = Flow(project)
            key = flow.scan()[0]
            proof = flow.material(key)
            self.assertEqual(proof['commit'], updated)
            self.assertEqual(proof['intent'], 'review this version')
            self.assertEqual(git(checkout, 'rev-parse', 'HEAD'), original)
            with self.assertRaises(ValueError):
                flow.record(key, 'review', {'outcome': 'passed', 'summary': 'wrong', 'requirements_sha': original})
            report = {'outcome': 'passed', 'summary': 'verified', 'requirements_sha': updated}
            self.assertEqual(flow.record(key, 'review', report)['stage'], 'design')
