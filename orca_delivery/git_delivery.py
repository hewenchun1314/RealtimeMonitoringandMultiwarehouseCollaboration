"""Local Git operations for the separate Orca delivery workflow."""

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile


_SHA = re.compile(r'(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})\Z')


def _git(repository, *arguments, check=True):
    environment = os.environ.copy()
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE',
                 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES'):
        environment.pop(name, None)
    environment['GIT_TERMINAL_PROMPT'] = '0'
    result = subprocess.run(['git', '-C', str(repository), *arguments], env=environment,
                            capture_output=True, encoding='utf-8', errors='surrogateescape')
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ValueError(f'Git {arguments[0]} failed in {repository}: {detail}')
    return result


def _ref(repository, ref):
    result = _git(repository, 'rev-parse', '--verify', '--quiet', ref, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def _ancestor(repository, ancestor, descendant):
    result = _git(repository, 'merge-base', '--is-ancestor', ancestor, descendant, check=False)
    if result.returncode not in (0, 1):
        raise ValueError(f'Git could not establish ancestry in {repository}')
    return result.returncode == 0


def _worktrees(repository):
    paths = {}
    for item in _git(repository, 'worktree', 'list', '--porcelain', '-z').stdout.split('\0\0'):
        path = branch = None
        for field in item.split('\0'):
            if field.startswith('worktree '):
                path = Path(field[9:]).resolve()
            elif field.startswith('branch '):
                branch = field[7:]
        if branch and path:
            paths[branch] = path
    return paths


def _save(path, value):
    with NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8', delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, ensure_ascii=True)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _slug(value):
    return re.sub(r'[^a-z0-9-]+', '-', value.lower()).strip('-')[:24] or 'item'


def prepare(state_dir: Path, entry: dict, item_key: str):
    """Create or resume the same candidate checkout from the original local target SHA."""
    source = Path(entry['path']).resolve(strict=True)
    actual_root = Path(_git(source, 'rev-parse', '--show-toplevel').stdout.rstrip('\r\n')).resolve()
    if source != actual_root:
        raise ValueError(f'Configured path is not the Git root: {source}')

    target = f'refs/heads/{entry["branch"]}'
    _git(source, 'check-ref-format', target)
    target_sha = _ref(source, target)
    if not target_sha:
        raise ValueError(f'Configured local target branch does not exist: {entry["branch"]}')

    identity = json.dumps([item_key, entry['key'], str(source), target], ensure_ascii=True)
    suffix = hashlib.sha256(identity.encode()).hexdigest()[:12]
    label = f'{_slug(item_key)}-{_slug(entry["key"])}-{suffix}'
    candidate = f'orca-delivery/{label}'
    candidate_ref = f'refs/heads/{candidate}'
    container = Path(state_dir).resolve() / 'worktrees'
    container.mkdir(parents=True, exist_ok=True)
    worktree = container / label
    reservation = worktree.with_suffix('.json')
    context = {'identity': identity, 'worktree': str(worktree), 'candidate_branch': candidate}
    if reservation.exists():
        saved = json.loads(reservation.read_text(encoding='utf-8'))
        if any(saved.get(key) != value for key, value in context.items()) or not _SHA.fullmatch(saved.get('base', '')):
            raise ValueError(f'Worktree reservation does not match the configured repository: {reservation}')
        base = saved['base']
    else:
        if worktree.exists() or worktree.is_symlink() or _ref(source, candidate_ref):
            raise ValueError(f'Candidate already exists without an Orca reservation: {candidate}')
        base = target_sha
        _save(reservation, dict(context, base=base))

    registered = _worktrees(source).get(candidate_ref)
    candidate_sha = _ref(source, candidate_ref)
    if candidate_sha and not _ancestor(source, base, candidate_sha):
        raise ValueError(f'Reserved candidate no longer descends from its baseline: {candidate}')
    if registered:
        if registered != worktree or not worktree.is_dir() or worktree.is_symlink():
            raise ValueError(f'Reserved candidate checkout is unavailable or moved: {candidate}')
    elif worktree.exists() or worktree.is_symlink():
        raise ValueError(f'Reserved checkout path is occupied: {worktree}')
    elif candidate_sha:
        _git(source, 'worktree', 'add', str(worktree), candidate)
    else:
        _git(source, 'worktree', 'add', '-b', candidate, str(worktree), base)
    return dict(entry, path=str(source), worktree=str(worktree), candidate_branch=candidate, base=base)


def _clean(repository, label):
    result = _git(repository, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    if result.stdout:
        raise ValueError(f'{label} worktree is dirty: {repository}')


def _approved_paths(approved):
    if not isinstance(approved, list) or not approved:
        raise ValueError('Development requires a nonempty list of approved repository paths')
    for path in approved:
        if (not isinstance(path, str) or not path or '\\' in path or ':' in path or
                any(part in ('', '.', '..') for part in path.rstrip('/').split('/'))):
            raise ValueError(f'Invalid approved repository path: {path!r}')
    return approved


def verify_candidate(record: dict, sha: str, allowed_files: list[str]):
    """Verify an actual clean checkout, complete commit ID, ancestry and all changed paths."""
    allowed = _approved_paths(allowed_files)
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise ValueError('A full candidate commit SHA is required')
    sha = sha.lower()
    base = record['base']
    if not isinstance(base, str) or not _SHA.fullmatch(base):
        raise ValueError('A full candidate baseline SHA is required')
    source = Path(record['path']).resolve(strict=True)
    worktree = Path(record['worktree']).resolve(strict=True)
    candidate_ref = f'refs/heads/{record["candidate_branch"]}'
    if _worktrees(source).get(candidate_ref) != worktree:
        raise ValueError(f'Candidate is not checked out in its registered worktree: {worktree}')
    if _ref(worktree, 'HEAD') != sha or _ref(source, candidate_ref) != sha:
        raise ValueError('Candidate SHA does not match the registered worktree HEAD')
    if sha == base or not _ancestor(source, base, sha):
        raise ValueError('Candidate must descend from its recorded baseline and contain a change')
    _clean(worktree, 'Candidate')

    # Disabling rename detection makes both paths of a rename visible to the scope check.
    changed = _git(worktree, 'diff', '--name-only', '--no-renames', '-z', base, sha, '--').stdout
    files = changed.rstrip('\0').split('\0') if changed else []
    if not files:
        raise ValueError('Candidate has no net file changes')
    outside = [path for path in files if not any(
        path.startswith(rule) if rule.endswith('/') else path == rule for rule in allowed)]
    if outside:
        raise ValueError(f'Candidate changes paths outside the approved scope: {outside!r}')
    return sha


def merge(record: dict, sha: str, allowed_files: list[str]):
    """Fast-forward exactly the configured local target and read back its commit."""
    sha = verify_candidate(record, sha, allowed_files)
    source = Path(record['path']).resolve(strict=True)
    target = f'refs/heads/{record["branch"]}'
    _git(source, 'check-ref-format', target)
    previous = _ref(source, target)
    if previous == sha:
        return sha
    if previous != record['base']:
        raise ValueError(f'Integration target moved from its recorded baseline: {record["branch"]}')
    checkout = _worktrees(source).get(target)
    if checkout:
        if checkout != source:
            raise ValueError(f'Integration target is checked out outside its configured checkout: {checkout}')
        _clean(checkout, 'Integration target')
        current = _git(checkout, 'symbolic-ref', '--quiet', 'HEAD', check=False).stdout.strip()
        if current != target or _ref(checkout, 'HEAD') != previous:
            raise ValueError('Integration checkout changed while preparing the fast-forward')
        _git(checkout, 'merge', '--ff-only', '--no-autostash', sha)
    else:
        _git(source, 'update-ref', '-m', 'Orca verified integration', target, sha, previous)
    if _ref(source, target) != sha:
        raise ValueError('Integration target did not read back the verified candidate SHA')
    return sha
