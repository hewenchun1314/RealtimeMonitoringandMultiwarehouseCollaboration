"""Establish the first scan, then start and check the local user monitor."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time


SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parent
CONFIG = ROOT / '.agents/zentao-project.json'
LOCAL = ROOT / '.local'
DATABASE = LOCAL / 'zentao-delivery-v2/workflow.sqlite3'
STATE_DIR = LOCAL / 'monitor-setup'
STATE = STATE_DIR / 'installation.json'
LOG = STATE_DIR / 'monitor.log'
READABLE_LOG = STATE_DIR / 'monitor-readable.log'
TASK = 'zentao-delivery-' + sha256(os.path.normcase(str(ROOT)).encode()).hexdigest()[:16]
SCRIPT_DIR = ROOT / '.agents/skills/zentao-autodelivery/scripts'
sys.path.insert(0, str(SCRIPT_DIR))

from portable_lock import file_lock


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}


def write_json(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf-8') as temporary:
        temp_path = Path(temporary.name)
        json.dump(data, temporary, ensure_ascii=False, indent=2)
        temporary.write('\n')
    try:
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def run_command(argv, *, env=None, checked=True):
    process = subprocess.run(argv, env=env, capture_output=True, text=True, encoding='utf-8',
                             errors='replace', timeout=35)
    if checked and process.returncode:
        raise RuntimeError(process.stderr.strip() or f'{argv[0]} exited {process.returncode}')
    return process


def windows_task(operation, command):
    executable = Path(command[0])
    windowless = executable.with_name('pythonw.exe')
    request = {'operation': operation, 'name': TASK,
               'executable': str(windowless if windowless.is_file() else executable),
               'arguments': subprocess.list2cmdline(command[1:])}
    powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    result = run_command([str(powershell), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                          '-File', str(ROOT / 'monitor-task.ps1')],
                         env={**os.environ, 'ZENTAO_SCHEDULE_REQUEST': json.dumps(request)})
    return result.stdout.strip()


def linux_task(operation, command):
    name = TASK + '.service'
    prefix = ['systemctl', '--user']
    if operation == 'status':
        output = run_command([*prefix, 'show', '--property=ActiveState,LoadState', name], checked=False)
        if 'LoadState=not-found' in output.stdout:
            return 'not_installed'
        if output.returncode:
            raise RuntimeError(output.stderr.strip() or 'systemd user session is unavailable')
        return 'running' if 'ActiveState=active' in output.stdout else 'stopped'
    if operation == 'pause':
        run_command([*prefix, 'disable', '--now', name])
        return
    config_home = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    path = config_home / 'systemd/user' / name
    argv = ' '.join(json.dumps(arg, ensure_ascii=False).replace('%', '%%').replace('$', '$$') for arg in command)
    unit = ('[Unit]\nDescription=ZenTao delivery monitor\n\n'
            f'[Service]\nExecStart={argv}\nRestart=on-failure\nRestartSec=10\n'
            'KillMode=process\n\n[Install]\nWantedBy=default.target\n')
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding='utf-8') != unit:
        raise RuntimeError('Existing systemd unit has a different command')
    if not path.exists():
        path.write_text(unit, encoding='utf-8')
    run_command([*prefix, 'daemon-reload'])
    run_command([*prefix, 'enable', '--now', name])


def mac_task(operation, command):
    domain = f'gui/{os.getuid()}'
    job = f'{domain}/{TASK}'
    path = Path.home() / 'Library/LaunchAgents' / (TASK + '.plist')
    if operation == 'status':
        result = run_command(['launchctl', 'print', job], checked=False)
        if result.returncode:
            run_command(['launchctl', 'print', domain])
            return 'not_installed'
        return 'running' if 'state = running' in result.stdout else 'stopped'
    if operation == 'pause':
        run_command(['launchctl', 'disable', job])
        if mac_task('status', command) != 'not_installed':
            run_command(['launchctl', 'bootout', job])
        return
    content = plistlib.dumps({'Label': TASK, 'ProgramArguments': command,
                              'RunAtLoad': True, 'KeepAlive': {'SuccessfulExit': False}})
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() != content:
        raise RuntimeError('Existing LaunchAgent has a different command')
    if not path.exists():
        path.write_bytes(content)
    run_command(['launchctl', 'enable', job])
    state = mac_task('status', command)
    if state == 'not_installed':
        run_command(['launchctl', 'bootstrap', domain, str(path)])
    elif state != 'running':
        run_command(['launchctl', 'kickstart', job])


def scheduler(operation, installation):
    command = [installation.get('python', sys.executable), '-B', str(SCRIPT), 'run']
    if sys.platform == 'win32':
        return windows_task(operation, command)
    if sys.platform == 'darwin':
        return mac_task(operation, command)
    if sys.platform.startswith('linux'):
        return linux_task(operation, command)
    raise RuntimeError(f'No user scheduler is configured for {sys.platform}')


def scope_hash(config):
    return sha256(json.dumps(config['zentao'], sort_keys=True).encode()).hexdigest()


def scan_result(proof):
    if (proof.get('complete') is True and proof.get('account_verified') is True
            and proof.get('project_id') and proof.get('scan_id')
            and proof.get('claim', {}).get('status') in ('baseline', 'scanned')):
        return {'scan_id': proof['scan_id'], 'project_id': proof['project_id'],
                'claim': proof['claim']['status']}
    return None


def latest_scan():
    latest = {}
    if LOG.is_file():
        with LOG.open(encoding='utf-8', errors='replace') as lines:
            for line in lines:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if 'scan' in message or message.get('status') in ('disabled', 'monitor_error'):
                    latest = message
    return latest


def status(installation):
    result = {'task': TASK, 'log': str(LOG), 'phase': 'not_installed'}
    if not installation:
        return result
    result['baseline'] = installation['baseline']
    result['scheduler'] = scheduler('status', installation)
    result['phase'] = 'stopped'
    if result['scheduler'] != 'running':
        return result
    with file_lock(STATE_DIR / 'watch.lock') as available:
        if available:
            result['phase'] = 'starting'
            return result
    watch = latest_scan()
    scan = scan_result(watch.get('scan', {}))
    config = read_json(CONFIG)
    if (not config.get('monitor', {}).get('enabled') or scope_hash(config) != installation['scope']):
        result.update(phase='blocked', reason='monitor settings or intake scope changed')
    elif (scan and scan['claim'] == 'scanned' and scan['scan_id'] != installation['baseline']['scan_id']
          and scan['project_id'] == installation['baseline']['project_id'] and DATABASE.is_file()):
        result.update(phase='ready', scan=scan)
    elif watch:
        result.update(phase='blocked', reason=watch.get('scan', {}).get('error') or watch.get('reason')
                      or 'background scan did not verify the intended project')
    else:
        result['phase'] = 'starting'
    return result


def wait_for_monitor(installation, duration):
    deadline = time.monotonic() + duration
    while True:
        result = status(installation)
        if result['phase'] in ('ready', 'blocked') or time.monotonic() >= deadline:
            return result
        time.sleep(2)


def enable(duration):
    from ledger import validate_config
    from monitor import scan_once

    config = read_json(CONFIG)
    validate_config(config)
    zentao = config['zentao']
    if (not zentao['assigned_to_accounts'] or not any(zentao['accepted_statuses'].values())
            or '.invalid' in zentao['base_url'] or zentao['project_name'] == 'CHANGE_ME'):
        raise ValueError('Complete the actual ZenTao host, project, assignees and accepted statuses')
    previous = read_json(STATE)
    scope = scope_hash(config)
    if previous and previous['scope'] != scope:
        raise ValueError('This local ledger was initialized for another intake scope. Verify migration first.')
    scheduler_state = scheduler('status', previous)
    if scheduler_state == 'running':
        if not previous:
            raise RuntimeError('An existing scheduled monitor owns this workspace')
        return wait_for_monitor(previous, duration)
    if not previous:
        proof_config = deepcopy(config)
        proof_config['monitor']['enabled'] = True
        result = scan_once(proof_config, dispatch=False)
        proof = result.get('scan', {})
        baseline = scan_result(proof)
        if not baseline:
            return {'phase': 'baseline_blocked', 'proof_dir': result.get('directory'),
                    'reason': proof.get('error') or proof.get('claim', {}).get('status')}
        previous = {'baseline': baseline, 'scope': scope, 'python': sys.executable,
                    'environment': {key: os.environ[key] for key in ('PATH', 'CODEX_HOME', 'JAVA_HOME')
                                    if key in os.environ}}
        write_json(STATE, previous)
    elif not DATABASE.is_file():
        raise RuntimeError('The initialized ledger is unavailable. Restore the ledger before restarting.')
    if read_json(CONFIG) != config:
        raise RuntimeError('Project settings changed during setup. Recheck the intended scope.')
    if not config['monitor']['enabled']:
        config['monitor']['enabled'] = True
        write_json(CONFIG, config)
    LOG.unlink(missing_ok=True)
    READABLE_LOG.unlink(missing_ok=True)
    scheduler('start', previous)
    return wait_for_monitor(previous, duration)


STATUS_TEXT = {
    'baseline': '建立基线',
    'scanned': '扫描完成',
    'partial': '扫描不完整',
    'stale': '观察时间过期',
    'scope_mismatch': '范围不匹配',
    'source_verification_required': '缺少来源校验',
    'disabled': '监测未启用',
    'monitor_error': '监测出错',
    'reserved': '已领取',
    'busy': '并发已满，等待空位',
    'no_candidate': '无待领工单',
    'queue_changed': '队列变化，下轮重试',
    'not_eligible': '复核后不符合接单条件',
    'stale_check': '复核时间过期',
    'detail_unverified': '原单复核失败，下轮重试',
    'worker_busy': '执行器忙',
    'worker_started': '执行器已启动',
    'git_preflight_passed': '需求仓预检通过',
    'git_preflight_busy': '需求仓预检忙（上一轮未收尾）',
    'git_preflight_failed': '需求仓预检失败',
    'git_preflight_skipped': '需求仓预检跳过',
    'preflight_reservation_retained': '保留领取等待重试',
    'worker_git_preflight_blocked': 'Git 预检未通过，暂停派发',
    'idle': '空闲',
}


def _text(value, limit=160):
    text = ' '.join(str(value).split())
    return text if len(text) <= limit else text[:limit] + '…'


def _label(status):
    return STATUS_TEXT.get(status, _text(status, 60))


def _identity(value):
    if not isinstance(value, list) or not value:
        return '0'
    head = '、'.join('#' + str(item) for item in value[:5])
    return f'{len(value)}（{head}{"…" if len(value) > 5 else ""}）'


def _admission(entry):
    if not isinstance(entry, dict):
        return _text(entry)
    item = entry.get('item') if isinstance(entry.get('item'), dict) else {}
    lead = f"#{item['id']} " if item.get('id') else ''
    label = _label(entry.get('status'))
    if entry.get('expires_at'):
        label += f"，租约至 {str(entry['expires_at'])[11:19]}"
    if entry.get('error'):
        label += f"，{_text(entry['error'], 80)}"
    return lead + label


def _writebacks(value):
    if not isinstance(value, dict):
        return _text(value)
    label = _label(value.get('status'))
    processed = value.get('processed')
    if isinstance(processed, dict) and processed:
        label += '，已处理 ' + '、'.join(f'{key} {count}' for key, count in processed.items())
    return label


def readable(message, stamp):
    """Turn one machine JSON line into a short human summary."""
    scan = message.get('scan')
    lines = []
    if isinstance(scan, dict) and scan:
        counts = scan.get('counts') if isinstance(scan.get('counts'), dict) else {}
        eligible = scan.get('eligible_ids') if isinstance(scan.get('eligible_ids'), dict) else {}
        claim = scan.get('claim') if isinstance(scan.get('claim'), dict) else {}
        pieces = [f"扫描 {str(scan.get('scan_id', '?'))[-12:]}",
                  f"项目 {scan.get('project_id', '?')}",
                  f"需求 {counts.get('story', 0)} / Bug {counts.get('bug', 0)}",
                  f"可领需求 {_identity(eligible.get('story'))}",
                  f"可领 Bug {_identity(eligible.get('bug'))}"]
        if claim.get('status'):
            pieces.append(_label(claim['status']))
        if scan.get('error'):
            pieces.append('错误：' + _text(scan['error']))
        lines.append(stamp + '  ' + ' · '.join(pieces))
    if message.get('status') in ('monitor_error', 'disabled'):
        reason = message.get('reason') or message.get('error') or ''
        lines.append(f"{stamp}  {_label(message['status'])}" + (f"：{_text(reason)}" if reason else ''))
        return '\n'.join(lines)
    admissions = message.get('admissions')
    if isinstance(admissions, list):
        for entry in admissions:
            lines.append(stamp + '  派发 → ' + _admission(entry))
    workers = message.get('workers') if isinstance(message.get('workers'), list) else None
    if workers:
        lines.append(stamp + '  执行器 → ' + '、'.join(_text(item, 80) for item in workers))
    writebacks = message.get('writebacks') if isinstance(message.get('writebacks'), dict) else {}
    if writebacks.get('status') not in (None, 'idle') or writebacks.get('processed') or message.get('notifications'):
        lines.append(stamp + '  回写 → ' + _writebacks(writebacks))
    if lines:
        return '\n'.join(lines)
    if set(message) - {'workers', 'writebacks', 'notifications', 'admissions'}:
        return stamp + '  ' + _text(json.dumps(message, ensure_ascii=False), 300)
    # Empty heartbeats repeat every ten seconds; only keep lines with real activity.
    return ''


class ReadableTee:
    """Keep the machine log parseable while writing a readable copy."""

    encoding = 'utf-8'

    def __init__(self, machine, readable_path):
        self.machine = machine
        self.readable = readable_path.open('w', encoding='utf-8')
        self.pending = ''
        self.readable.write('# 禅道自动交付监测 · 可读日志；原始 JSON 见 monitor.log\n')

    def write(self, text):
        self.machine.write(text)
        self.pending += text
        while '\n' in self.pending:
            line, self.pending = self.pending.split('\n', 1)
            if line.strip():
                self._emit(line)

    def _emit(self, line):
        stamp = time.strftime('%Y-%m-%d %H:%M:%S')
        try:
            message = json.loads(line)
        except ValueError:
            self.readable.write(f'{stamp}  {_text(line, 500)}\n')
        else:
            if not isinstance(message, dict):
                self.readable.write(f'{stamp}  {_text(line, 300)}\n')
            else:
                block = readable(message, stamp)
                if block:
                    self.readable.write(block + '\n')
        self.readable.flush()

    def flush(self):
        self.machine.flush()
        self.readable.flush()

    def close(self):
        self.readable.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()


def watch():
    installation = read_json(STATE)
    if not installation:
        return 1
    with file_lock(STATE_DIR / 'watch.lock') as acquired:
        if not acquired:
            return 1
        with LOG.open('w', encoding='utf-8') as log, ReadableTee(log, READABLE_LOG) as tee, \
                redirect_stdout(tee), redirect_stderr(tee):
            config = read_json(CONFIG)
            if (not DATABASE.is_file() or not config.get('monitor', {}).get('enabled')
                    or scope_hash(config) != installation['scope']):
                print(json.dumps({'status': 'monitor_error', 'reason': 'baseline ledger or intake settings changed'}),
                      flush=True)
                return 1
            os.environ.update(installation['environment'])
            # A windowless Windows task still launches worker subprocesses through the console interpreter.
            sys.executable = installation['python']
            from monitor import main
            return main(['--watch'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('enable', 'status', 'pause', 'run'))
    parser.add_argument('--wait-seconds', type=int, default=120)
    args = parser.parse_args()
    os.chdir(ROOT)
    for name, path in (('ZENTAO_DELIVERY_CONFIG', CONFIG), ('ZENTAO_DELIVERY_DATABASE', DATABASE)):
        value = os.environ.get(name)
        if value and Path(value).resolve() != path:
            parser.error(f'{name} points outside this installation')
        os.environ[name] = str(path)
    if args.operation == 'run':
        return watch()
    try:
        if args.operation == 'status':
            result = status(read_json(STATE))
        else:
            with file_lock(STATE_DIR / 'setup.lock') as acquired:
                if not acquired:
                    raise RuntimeError('Another setup command is already active')
                if args.operation == 'enable':
                    result = enable(args.wait_seconds)
                else:
                    installation = read_json(STATE)
                    if installation and scheduler('status', installation) != 'not_installed':
                        scheduler('pause', installation)
                    result = status(installation)
        print(json.dumps(result, ensure_ascii=True))
        return int(args.operation == 'enable' and result['phase'] != 'ready')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({'phase': 'blocked', 'task': TASK, 'reason': str(error)}, ensure_ascii=True))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
