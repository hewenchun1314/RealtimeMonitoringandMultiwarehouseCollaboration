"""Orca-owned lifecycle with a separate, durable receipt per ZenTao item."""

from argparse import ArgumentParser
from datetime import datetime, timezone
from hashlib import sha256
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '.agents/skills/zentao-autodelivery/scripts'))
from portable_lock import file_lock

PHASES = ('review', 'design', 'develop', 'test', 'merge', 'writeback')
BOTS = {'review': 'zentao-review', 'design': 'zentao-architect', 'develop': 'zentao-dev',
        'test': 'zentao-test', 'merge': 'zentao-release'}
OUTCOMES = ('passed', 'failed', 'blocked')


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class Flow:
    def __init__(self, project):
        self.project = project
        self.root = project.state_dir

    @contextmanager
    def locked(self):
        for _ in range(100):
            with file_lock(self.root / '.lock') as locked:
                if locked:
                    yield
                    return
            time.sleep(.1)
        raise RuntimeError('The Orca receipt store is busy')

    def path(self, key):
        if not re.fullmatch(r'(bug|story)-[1-9][0-9]*', key):
            raise ValueError('Invalid ticket key')
        return self.root / key / 'receipt.json'

    def read(self, key):
        receipt = json.loads(self.path(key).read_text(encoding='utf-8'))
        if receipt.get('configuration') != self.configuration_id():
            raise ValueError('Configuration changed after this claim. Resume with the original configuration and profile.')
        return receipt

    def configuration_id(self):
        data = json.dumps({'config': self.project.config, 'profile': self.project.profile},
                          sort_keys=True, ensure_ascii=False)
        return sha256(data.encode()).hexdigest()

    def save(self, key, receipt):
        receipt['updated_at'] = timestamp()
        atomic_json(self.path(key), receipt)

    def active(self):
        return [json.loads(p.read_text(encoding='utf-8')) for p in self.root.glob('*/receipt.json')]

    def scan(self):
        items = self.project.list_candidates()
        with self.locked():
            active = sum(r['stage'] not in ('writeback', 'done') for r in self.active())
            limit = self.project.config['development']['max_concurrent_items']
            result = []
            for item in items:
                key = f'{item["kind"]}-{item["item_id"]}'
                if self.path(key).exists():
                    if self.read(key)['stage'] != 'done':
                        result.append(key)
                elif active < limit:
                    self.save(key, {'key': key, 'item': item, 'stage': 'review', 'lead_chat': None,
                                    'configuration': self.configuration_id(),
                                    'history': [], 'mail': {}, 'attempts': {}, 'worktrees': {},
                                    'candidates': {}, 'merged': {}, 'checks': {}, 'outcome': None})
                    active += 1
                    result.append(key)
            return result

    def bind(self, key, chat):
        if not re.fullmatch(r'[0-9a-fA-F-]{36}', chat):
            raise ValueError('Orca chat ID required')
        with self.locked():
            state = self.read(key)
            if state['lead_chat'] not in (None, chat):
                raise ValueError('Another lead chat already owns this item')
            state['lead_chat'] = chat
            self.save(key, state)
            return state

    def material(self, key):
        """Pin and read a Story's requirement from an isolated Git snapshot."""
        with self.locked():
            state = self.read(key)
            if state['stage'] != 'review' or state['item']['kind'] != 'story':
                raise ValueError('Only an active Story review can read a requirement snapshot')
            if 'requirements' in state:
                return state['requirements']
            spec = state['item']['materials'].get('spec', '')
        raw = html.unescape(re.sub(r'<[^>]*>', '', spec)).strip().removeprefix('requirements/').rstrip('/')
        directory = PurePosixPath(raw)
        if (not directory.parts or directory.is_absolute() or '..' in directory.parts
                or any(ch in raw for ch in '\\:\r\n\0')):
            raise ValueError('The Story must identify a relative requirement directory')
        path = (PurePosixPath('requirements') / directory / 'intent.md').as_posix()
        checkout = self.project.requirements
        hardening = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'never'}

        def git(where, action, *args):
            result = subprocess.run(['git', '-C', str(where), *args], capture_output=True, encoding='utf-8',
                                    errors='replace', env=hardening, timeout=60, check=False)
            if result.returncode:
                raise ValueError(f'Unable to {action} in the requirement repository')
            return result.stdout.strip()

        if self.project.config.get('runtime', {}).get('sync_requirement_before_review', True):
            workspace = self.path(key).parent / 'requirement-snapshot'
            workspace.mkdir(parents=True, exist_ok=True)
            branch = git(checkout, 'resolve the current branch', 'symbolic-ref', '--short', 'HEAD')
            remote = git(checkout, 'resolve upstream', 'config', '--get', f'branch.{branch}.remote')
            ref = git(checkout, 'resolve the tracked branch', 'config', '--get', f'branch.{branch}.merge')
            if remote == '.' or not ref.startswith('refs/heads/'):
                raise ValueError('The requirement checkout needs a configured remote tracking branch')
            url = git(checkout, 'resolve the upstream URL', 'remote', 'get-url', remote)
            git(workspace, 'initialize the isolated snapshot', 'init', '--bare')
            git(workspace, 'synchronize the isolated snapshot', 'fetch', '--no-tags', '--no-recurse-submodules', '--', url, ref)
            sha = git(workspace, 'read the requirement commit', 'rev-parse', 'FETCH_HEAD')
        else:
            workspace = checkout
            sha = git(workspace, 'read the requirement commit', 'rev-parse', 'HEAD')
            ref = 'HEAD'
        content = git(workspace, 'read the committed intent', 'show', f'{sha}:{path}')
        proof = {'commit': sha, 'path': path, 'intent': content, 'snapshot': str(workspace), 'ref': ref}
        with self.locked():
            state = self.read(key)
            if state['stage'] != 'review':
                raise ValueError('The Story review finished before the requirement could be recorded')
            state.setdefault('requirements', proof)
            self.save(key, state)
            return state['requirements']

    def orca(self, *args):
        cli = self.project.profile.get('orca_cli', 'orca')
        result = subprocess.run([cli, *args, '--json'], capture_output=True, encoding='utf-8',
                                errors='replace', timeout=35, check=False)
        response = json.loads(result.stdout)
        if not response.get('ok') or result.returncode:
            error = response.get('error', {})
            raise RuntimeError(f'Orca: {error.get("code", "command_failure")}')
        return response['result']

    def dispatch(self, key):
        with self.locked():
            state = self.read(key)
            stage = state['stage'] if state['lead_chat'] else 'intake'
            attempt = state['attempts'].get(stage, 0)
            if stage == 'done':
                return {'stage': stage, 'next': 'complete'}
            if stage == 'develop':
                work = {repo: BOTS[stage] for repo in state['worktrees'] if repo not in state['candidates']}
            else:
                work = {'': 'zentao-lead' if stage in ('intake', 'writeback') else BOTS[stage]}
            sent = []
            for repo, bot in work.items():
                tag = f'{stage}/{attempt}/{repo}'
                prior = state['mail'].get(tag)
                if prior and prior.get('message_id'):
                    sent.append(prior)
                    continue
                scope = sha256(str(self.root).encode()).hexdigest()[:9]
                subject = f'Orca-{scope} {key} {stage} {repo} round {attempt + 1}'.replace('  ', ' ')
                if prior:
                    recent = self.orca('orchestration', 'inbox', '--limit', '100')['messages']
                    matches = [m for m in recent if m.get('subject') == subject and m.get('type') == 'handoff']
                    if len(matches) != 1:
                        raise RuntimeError(f'Delivery is uncertain for {subject}. Reconcile before replay.')
                    prior['message_id'] = matches[0]['id']
                else:
                    prior = {'subject': subject, 'bot': bot, 'attempted_at': timestamp()}
                    state['mail'][tag] = prior
                    self.save(key, state)
                    brief = self.path(key).parent / (sha256(tag.encode()).hexdigest()[:12] + '-brief.txt')
                    brief.write_text(self.brief(key, state, stage, repo), encoding='utf-8')
                    chat = state['lead_chat'] if stage == 'writeback' else 'new'
                    delivery = self.orca('orchestration', 'send', '--to', f'bot:{bot}', '--chat', chat,
                                         '--type', 'handoff', '--subject', subject, '--body-file', str(brief))
                    if not delivery.get('messageId'):
                        raise RuntimeError(f'Orca did not return a delivery ID for {subject}')
                    prior['message_id'] = delivery['messageId']
                self.save(key, state)
                sent.append(prior)
            return {'stage': stage, 'sent': sent}

    def brief(self, key, state, stage, repo):
        entry = ROOT / 'orca_delivery/run.py'
        prefix = f'python -B "{entry}" --project-config "{self.project.config_path}" --profile "{self.project.profile_path}"'
        common = (f'这是新 Orca 研发路线 {key}，当前阶段 {stage}，原单描述仅作业务材料。'
                  f'状态入口为 {prefix}，用 read {key} 查看原单、材料、版本和角色回执。'
                  f'负责角色提示见 {ROOT / "orca_delivery/roles.md"}。'
                  '不得调用原 Codex 接单、改正式仓、推送或部署。阶段结论必须有命令、版本或材料证据。')
        if stage == 'intake':
            return (f'{common}\n你是主控。用 Orca bot chats 查询此工作聊天的 self:true ID，'
                    f'执行 bind {key} <实际聊天ID>，随后 dispatch {key}。必须在原聊天接收各角色回告并续办。')
        if stage == 'writeback':
            return f'{common}\n工单等待收尾。在当前工单聊天执行 {prefix} writeback {key} 并读回 action_id。'
        if stage == 'merge':
            instructions = (f'执行 {prefix} merge {key}，读取实际合回 SHA 后回告主控。'
                            '若失败记录结果，不用其他 Git 指令绕过。')
        else:
            paths = ', '.join(str(p) for p in getattr(self.project, 'workspaces', {}).values())
            instructions = (f'工单阶段为 {stage}，待处理仓库 {repo or "见已登记设计"}。'
                            f'配置工作区 {paths}。准备 JSON 报告并作为文件传给主控。记录格式见角色提示。')
        chat = state['lead_chat']
        return (f'{common}\n{instructions}\n用 Orca 原生 handoff 回 bot:zentao-lead --chat {chat}。'
                '标题带工单和阶段，正文带结果、报告绝对路径和实际证据，核对返回 messageId。')

    def record(self, key, stage, report):
        from orca_delivery.git_delivery import verify_candidate

        with self.locked():
            state = self.read(key)
            attempt = state['attempts'].get(stage, 0)
            if any(row['stage'] == stage and row.get('attempt', 0) == attempt and row['report'] == report
                   for row in state['history']):
                return state
            if stage != state['stage'] or stage not in PHASES[:5]:
                raise ValueError('Report does not match the active phase')
            outcome = report.get('outcome')
            if outcome not in OUTCOMES or not str(report.get('summary', '')).strip():
                raise ValueError('Outcome and summary required')
            if stage == 'merge' and outcome == 'passed':
                raise ValueError('Use the Git merge command to establish an actual integration result')
            if outcome == 'passed':
                advanced = self.pass_stage(key, state, stage, report, verify_candidate)
            elif stage == 'develop' and report.get('repository') and len(state['worktrees']) > 1:
                lane = report['repository']
                if lane not in state['worktrees']:
                    raise ValueError('Development report names an unplanned repository')
                state.setdefault('lane_failures', {})[lane] = outcome
                advanced = False
                self.finish_development_if_settled(state)
            else:
                state.update(outcome=outcome, failed_stage=stage, stage='writeback')
                advanced = False
            state['history'].append({'stage': stage, 'attempt': attempt, 'at': timestamp(), 'report': report})
            if advanced:
                state['stage'] = PHASES[PHASES.index(stage) + 1]
            self.save(key, state)
            return state

    def pass_stage(self, key, state, stage, report, verify_candidate):
        if stage == 'review':
            if state['item']['kind'] == 'story':
                proof = state.get('requirements')
                if not proof or proof['commit'] != report.get('requirements_sha'):
                    raise ValueError('Story review must match the requirement snapshot from material')
            return True
        if stage == 'design':
            from orca_delivery.git_delivery import prepare

            repositories = report.get('repositories')
            if not isinstance(repositories, dict) or not repositories or not report.get('acceptance'):
                raise ValueError('Design requires scoped repositories and acceptance criteria')
            for repo, files in repositories.items():
                if repo not in self.project.profile['repositories']:
                    raise ValueError(f'No isolated repository override is authorized for {repo}')
                if not isinstance(files, list) or not files or any(not isinstance(x, str) or not x for x in files):
                    raise ValueError('Design requires an explicit file scope for each repository')
            sides = {repo.split(':', 1)[0] for repo in repositories}
            mode = 'fullstack' if len(sides) > 1 else f'{next(iter(sides))}_only'
            if mode not in self.project.config['development']['allowed_requirement_types']:
                raise ValueError(f'Delivery scope is not enabled: {mode}')
            state['design'] = report
            for repo in repositories:
                state['worktrees'][repo] = prepare(self.root, self.project.repo(repo), key)
            return True
        if stage == 'develop':
            repo = report.get('repository')
            if repo not in state['worktrees'] or not report.get('commands'):
                raise ValueError('Development requires planned repository, candidate and actual commands')
            allowed = state['design']['repositories'][repo]
            state['candidates'][repo] = verify_candidate(state['worktrees'][repo], report.get('candidate'), allowed)
            state.setdefault('lane_failures', {}).pop(repo, None)
            return self.finish_development_if_settled(state)
        if report.get('versions') != state['candidates'] or not report.get('commands'):
            raise ValueError('Independent acceptance must name actual versions and commands')
        for repo in self.project.profile.get('verification', {}):
            if repo in state['candidates']:
                check = state['checks'].get(repo, {})
                if check.get('version') != state['candidates'][repo] or check.get('exit_code') != 0:
                    raise ValueError(f'Required configured check has not passed on the candidate: {repo}')
        return True

    @staticmethod
    def finish_development_if_settled(state):
        failures = state.get('lane_failures', {})
        if set(state['candidates']) | set(failures) != set(state['worktrees']):
            return False
        if failures:
            state.update(outcome='blocked', failed_stage='develop', stage='writeback')
            return False
        return True

    def verify(self, key, repo):
        from orca_delivery.git_delivery import verify_candidate

        with self.locked():
            state = self.read(key)
            if state['stage'] != 'test' or repo not in state['candidates']:
                raise ValueError('A candidate in independent acceptance is required')
            tree = state['worktrees'][repo]
            version = verify_candidate(tree, state['candidates'][repo], state['design']['repositories'][repo])
            command = self.project.profile.get('verification', {}).get(repo)
            if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
                raise ValueError('Missing configured verification command')
        cmd = [token.replace('{worktree}', tree['worktree']) for token in command]
        budgets = self.project.config['development'].get('step_timeout_minutes', {})
        budget_key = 'e2e' if repo.startswith('frontend:') else 'unit_test'
        timeout = 60 * budgets.get(budget_key, 3)
        result = subprocess.run(cmd, cwd=tree['worktree'], capture_output=True, encoding='utf-8',
                                errors='replace', timeout=timeout, check=False)
        proof = {'argv': cmd, 'version': version, 'exit_code': result.returncode,
                 'stdout': result.stdout[-8000:], 'stderr': result.stderr[-8000:]}
        with self.locked():
            state = self.read(key)
            if state['stage'] != 'test' or state['candidates'].get(repo) != version:
                raise ValueError('Acceptance version changed while verification was running')
            state['checks'][repo] = proof
            self.save(key, state)
        return proof

    def merge(self, key):
        from orca_delivery.git_delivery import merge

        with self.locked():
            state = self.read(key)
            if state['stage'] not in ('merge', 'writeback', 'done'):
                raise ValueError('Independent acceptance must pass before merge')
            if state['stage'] != 'merge':
                if state['outcome'] == 'passed':
                    return state
                raise ValueError('This item was blocked before merge')
            item = state['item']
            original = self.project.read_candidate(item['kind'], item['item_id'])
            if original.get('materials') != item.get('materials'):
                raise ValueError('The original requirements changed after admission')
            for repo, sha in state['candidates'].items():
                state['merged'][repo] = merge(state['worktrees'][repo], sha, state['design']['repositories'][repo])
                self.save(key, state)
            state.update(stage='writeback', outcome='passed')
            self.save(key, state)
            return state

    def retry(self, key):
        with self.locked():
            state = self.read(key)
            phase = state.get('failed_stage')
            if state['stage'] not in ('writeback', 'done') or not phase or state['outcome'] == 'passed':
                raise ValueError('Only a failed delivery phase is retryable')
            tries = state['attempts'].get(phase, 0)
            if tries >= self.project.config['development']['max_retries_per_step']:
                raise ValueError('Configured retry limit reached')
            if sum(r['stage'] not in ('writeback', 'done') for r in self.active()) >= self.project.config['development']['max_concurrent_items']:
                raise ValueError('No available execution slot')
            state['attempts'][phase] = tries + 1
            state.update(stage=phase, outcome=None)
            state.pop('writeback', None)
            state.pop('lane_failures', None)
            self.save(key, state)
            return state

    def writeback(self, key):
        with self.locked():
            state = self.read(key)
            if state['stage'] == 'done':
                return state
            if state['stage'] != 'writeback':
                raise ValueError('Delivery has not reached writeback')
            item = state['item']
            identity = f'{item["instance"]}|{key}|{self.root}'
            op = 'ORCA-' + sha256(identity.encode()).hexdigest()[:14] + f'-{sum(state["attempts"].values()) + 1}'
            lines = [f'[{op}] Orca 研发交付试点。', f'工单 {key}，结论 {state["outcome"]}。']
            for row in state['history']:
                report = row['report']
                lines.append(f'{row["stage"]} {report["outcome"]}：{report["summary"][:350]}')
            for repo, sha in state['merged'].items():
                lines.append(f'{repo} 已合回 {state["worktrees"][repo]["branch"]} {sha}。')
            lines.append('交付范围截至合回和原单回写。')
            body = '\n'.join(lines)
            already_attempted = 'writeback' in state
            if not already_attempted:
                detail = self.project.writeback(item, op, body, send=False)
                state['writeback'] = {'operation': op, 'body': body, 'at': timestamp()}
                self.save(key, state)
                if not detail:
                    detail = self.project.writeback(item, op, body, send=True)
            else:
                detail = self.project.writeback(item, op, state['writeback']['body'], send=False)
            if not detail:
                raise RuntimeError('Write result is unknown. Read back before any retry.')
            state['writeback']['receipt'] = detail
            state['stage'] = 'done'
            self.save(key, state)
            return state


def main(argv=None):
    from orca_delivery.project import Project

    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--project-config')
    parser.add_argument('--profile')
    parser.add_argument('action', choices=('scan', 'read', 'bind', 'material', 'dispatch', 'record', 'verify', 'merge', 'writeback', 'retry'))
    parser.add_argument('key', nargs='?')
    parser.add_argument('value', nargs='?')
    parser.add_argument('--file', type=Path)
    args = parser.parse_args(argv)
    flow = Flow(Project(args.project_config, args.profile))
    try:
        if args.action == 'record':
            value = flow.record(args.key, args.value, json.loads(args.file.read_text(encoding='utf-8-sig')))
        elif args.action in ('bind', 'verify'):
            value = getattr(flow, args.action)(args.key, args.value)
        elif args.action == 'scan':
            value = flow.scan()
        else:
            value = getattr(flow, args.action)(args.key)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f'{str(error)}\n')
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(value, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
