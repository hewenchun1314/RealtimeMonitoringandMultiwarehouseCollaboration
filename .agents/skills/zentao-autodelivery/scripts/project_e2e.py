"""Validate project startup data and identify the listeners owned by an E2E run."""

from collections import defaultdict
import ctypes
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

from service_runtime import command_args


def loopback_origin(value):
    if not isinstance(value, str) or any(char.isspace() or char == '\\' for char in value):
        raise ValueError('Use a local HTTP origin')
    address = urlsplit(value)
    if (address.scheme not in ('http', 'https') or address.hostname not in ('127.0.0.1', 'localhost', '::1')
            or address.username is not None or address.password is not None or address.path not in ('', '/')
            or address.port == 0 or address.query or address.fragment):
        raise ValueError('Use a local HTTP origin')
    return f'{address.scheme}://{address.netloc}'


def port_for(address):
    return address.port or (443 if address.scheme == 'https' else 80)


def valid_port(port):
    return type(port) is int and 1 <= port <= 65535


def project_e2e_profile(data, versions):
    if not isinstance(data, dict):
        raise ValueError('Project E2E entry must return a startup object')
    profile = data.copy()
    profile['origin'] = loopback_origin(data.get('origin'))
    origin_port = port_for(urlsplit(profile['origin']))
    profile['start_command'] = command_args(data.get('start_command'))
    witness = data.get('witness', 'listeners')
    if witness not in ('listeners', 'node'):
        raise ValueError('Invalid project E2E version witness')
    ports = data.get('application_ports', {app: origin_port for app in versions})
    if (not isinstance(ports, dict) or ports.keys() != versions.keys() or not all(map(valid_port, ports.values()))
            or (witness == 'listeners' and len(set(ports.values())) != len(ports))):
        raise ValueError('Project E2E must declare a listener for every selected application')
    profile['application_ports'] = ports
    needed = {origin_port, *ports.values()}
    startup_ports = data.get('startup_ports', sorted(needed))
    if not isinstance(startup_ports, list) or not all(map(valid_port, startup_ports)) or not needed <= set(startup_ports):
        raise ValueError('Project E2E startup ports must include all application ports')
    profile['startup_ports'] = startup_ports
    environment = data.get('startup_env', {})
    protected = {'PATH', 'HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'SYSTEMROOT', 'WINDIR', 'NODE_OPTIONS',
                 'NODE_PATH', 'PYTHONPATH', 'PYTHONHOME', 'DOCKER_CONFIG', 'KUBECONFIG'}
    if not isinstance(environment, dict) or any(
            not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key) or key.upper() in protected
            or key.upper().startswith('ZENTAO_') or not isinstance(value, str) or '\0' in value
            for key, value in environment.items()):
        raise ValueError('Invalid project startup environment')
    prefixes = data.get('diagnostic_prefixes', [])
    if not isinstance(prefixes, list) or any(not isinstance(prefix, str) or not prefix.startswith('/')
                                            or prefix.startswith('//') for prefix in prefixes):
        raise ValueError('Invalid project E2E diagnostic paths')
    login = data.get('login')
    if login is not None:
        selectors = data.get('selectors')
        if (not isinstance(login, dict) or not isinstance(login.get('path'), str)
                or not isinstance(selectors, dict) or not {'username', 'password', 'submit'} <= selectors.keys()):
            raise ValueError('Project login requires its path and form selectors')
    if data.get('work_area_path') and (not login or not data.get('default_work_area', {}).get('name')):
        raise ValueError('Project work-area selection requires login and a default work area')
    return profile


def project_resource_evidence(options, report, listeners_before, listeners_after):
    ports = options['projectListeners']
    if not listeners_before or listeners_before != listeners_after or listeners_before.keys() != ports.keys():
        return False
    resources = report.get('candidate_resources')
    if not isinstance(resources, list) or len(resources) != len(ports):
        return False
    found = {}
    for entry in resources:
        try:
            address = urlsplit(entry['url'])
            loopback_origin(f'{address.scheme}://{address.netloc}')
            app = entry['app']
            if not address.path or app in found or port_for(address) != ports.get(app):
                return False
            found[app] = entry
        except (KeyError, TypeError, ValueError):
            return False
    return found.keys() == ports.keys()


def _process_parents():
    if os.name != 'nt':
        output = subprocess.check_output(['ps', '-axo', 'pid=,ppid='], text=True, timeout=5)
        return {int(pid): int(parent) for pid, parent in map(str.split, output.splitlines())}
    # Query the process tree without running a PowerShell profile in the host stage.
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD), ('pid', wintypes.DWORD),
                    ('heap', ctypes.c_size_t), ('module', wintypes.DWORD), ('threads', wintypes.DWORD),
                    ('parent', wintypes.DWORD), ('priority', wintypes.LONG), ('flags', wintypes.DWORD),
                    ('exe', wintypes.WCHAR * 260)]

    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    api.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    api.Process32FirstW.argtypes = api.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = api.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        parents = {}
        row = ProcessEntry(size=ctypes.sizeof(ProcessEntry))
        more = api.Process32FirstW(snapshot, ctypes.byref(row))
        while more:
            parents[row.pid] = row.parent
            more = api.Process32NextW(snapshot, ctypes.byref(row))
        return parents
    finally:
        api.CloseHandle(snapshot)


def _owned_processes(root):
    children = defaultdict(list)
    parents = _process_parents()
    if root not in parents:
        return set()
    for pid, parent in parents.items():
        children[parent].append(pid)
    owned, pending = {root}, [root]
    while pending:
        descendants = set(children[pending.pop()]) - owned
        owned.update(descendants)
        pending.extend(descendants)
    return owned


def _listener_owners(ports, owned):
    result = defaultdict(set)
    if os.name == 'nt':
        executable = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'netstat.exe'
        output = subprocess.check_output([str(executable), '-ano'], text=True, timeout=8)
        for fields in map(str.split, output.splitlines()):
            if len(fields) == 5 and fields[0] == 'TCP' and fields[2].endswith(':0'):
                port = int(fields[1].rsplit(':', 1)[-1])
                if port in ports:
                    result[port].add(int(fields[4]))
    elif sys.platform.startswith('linux'):
        sockets = defaultdict(set)
        for file in (Path('/proc/net/tcp'), Path('/proc/net/tcp6')):
            try:
                rows = file.read_text(encoding='ascii').splitlines()[1:]
            except FileNotFoundError:
                continue
            for fields in map(str.split, rows):
                port = int(fields[1].rsplit(':', 1)[-1], 16)
                if fields[3] == '0A' and port in ports:
                    sockets[port].add(fields[9])
        inode_owner = defaultdict(set)
        for pid in owned:
            try:
                for descriptor in Path('/proc', str(pid), 'fd').iterdir():
                    try:
                        match = re.fullmatch(r'socket:\[(\d+)\]', os.readlink(descriptor))
                        if match:
                            inode_owner[match[1]].add(pid)
                    except FileNotFoundError:
                        continue
            except (FileNotFoundError, PermissionError):
                continue
        for port, inodes in sockets.items():
            for inode in inodes:
                result[port].update(inode_owner.get(inode, {0}))
    else:
        for port in ports:
            probe = subprocess.run(['lsof', '-nP', f'-iTCP:{port}', '-sTCP:LISTEN', '-t'],
                                   check=False, capture_output=True, text=True, timeout=5)
            result[port].update(int(line) for line in probe.stdout.splitlines())
    return result


def verified_project_listeners(ports, root_pid):
    owned = _owned_processes(root_pid)
    listeners = _listener_owners(ports.values(), owned)
    if any(not listeners[port] or not listeners[port] <= owned for port in ports.values()):
        return {}
    return {app: sorted(listeners[port]) for app, port in ports.items()}
