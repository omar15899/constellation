"""Exact-content publication with isolated indexes and recoverable Git intents.

Tracked publication binds a reviewed tree to its destination. Native Git
commands use their project validators, including those forwarded by a legacy
Constellation hooks directory.
Local records and reviewer names are accountable declarations, not a security
boundary against a user who can rewrite the repository or these records.
"""

from __future__ import annotations

import contextlib
import copy
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tempfile
from typing import Any, Iterator, Sequence
from urllib.parse import urlsplit

from .platform_support import (IS_WINDOWS, git_executable, is_reparse, read_ledger_record,
                               replace_ledger_record, secure_mkdir, validate_windows_lookup)

LEGACY_HOOKS = Path(__file__).resolve().parents[1] / 'git-hooks'
REVIEWED_PUSH_TARGET = 'CONSTELLATION_REVIEWED_PUSH_TARGET'


class GitError(RuntimeError):
    """A publication invariant or Git operation failed."""


class _RecordedPublication(GitError):
    """The same task already has a durable commit or recovery intent."""


def _run(root: str | Path, *args: str, data: bytes | None = None,
         index: str | Path | None = None, timeout: int = 60,
         reviewed_push_target: str | None = None,
         allowed_exit: tuple[int, ...] = (0,)) -> bytes:
    """Run Git with no inherited repository redirection and bounded execution."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    # check-ignore reads literal names from stdin and rejects this global flag.
    if args[0] != 'check-ignore':
        env['GIT_LITERAL_PATHSPECS'] = '1'
    env['GIT_NO_REPLACE_OBJECTS'] = '1'
    env['GIT_TERMINAL_PROMPT'] = '0'
    env.pop(REVIEWED_PUSH_TARGET, None)
    if reviewed_push_target is not None:
        env[REVIEWED_PUSH_TARGET] = reviewed_push_target
    if index is not None:
        env['GIT_INDEX_FILE'] = str(index)
    executable = git_executable(project=Path(root).absolute())
    try:
        result = subprocess.run([executable, '--no-replace-objects', '-C', str(root), *args], input=data,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError('Git operation failed or timed out; inspect local intent') from exc
    if result.returncode not in allowed_exit:
        # Do not persist or echo repository data, URLs, or credential helpers.
        hint = _failure_hint(result.stderr)
        raise GitError(f'Git {args[0]} failed (exit {result.returncode}){hint}')
    return result.stdout


def _failure_hint(stderr: bytes) -> str:
    """Classify common failures without relaying paths, credentials or server text."""
    message = stderr.lower()
    for markers, hint in (
        ((b'gh006', b'gh013', b'protected branch'), 'remote branch protection or ruleset'),
        ((b'non-fast-forward', b'fetch first', b'stale info'), 'remote changed or histories diverged'),
        ((b'authentication failed', b'publickey', b'could not read username'), 'check Git authentication'),
        ((b'permission to ', b'write access to repository not granted', b'error: 403'), 'check remote access'),
        ((b'could not resolve host', b'could not resolve hostname', b'failed to connect'), 'check connectivity'),
        ((b'permission denied', b'read-only file system', b'operation not permitted'),
         'check client sandbox and filesystem permissions with doctor ROOT'),
        ((b'index.lock',), 'another Git operation may hold the index'),
        ((b'ignored by one of your', b'ignored by your'), 'inspect Git ignore rules with doctor ROOT PATH'),
    ):
        if any(marker in message for marker in markers):
            return f' ({hint})'
    return ''


def _text(root: str | Path, *args: str, **kwargs: Any) -> str:
    return _run(root, *args, **kwargs).decode('utf-8', 'surrogateescape').strip()


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=True).encode()).hexdigest()


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else 'missing'


def _git_dir(root: str | Path) -> Path:
    return Path(_text(root, 'rev-parse', '--absolute-git-dir'))


def _upstream(root: str | Path, branch: str) -> tuple[str, str] | None:
    """Read a single branch upstream, rejecting partial or ambiguous configuration."""
    def values(key: str) -> list[str]:
        return _text(root, 'config', '--get-all', f'branch.{branch}.{key}', allowed_exit=(0, 1)).splitlines()

    remotes, refs = values('remote'), values('merge')
    if not remotes and not refs:
        return None
    if (len(remotes) != 1 or len(refs) != 1 or not refs[0].startswith('refs/heads/')
            or remotes[0] == '.' or remotes[0].startswith('-')
            or remotes[0] not in _text(root, 'remote').splitlines()):
        raise GitError('The branch needs one remote upstream or an explicit publication destination')
    _run(root, 'check-ref-format', refs[0])
    return remotes[0], refs[0]


def target(root: str | Path, remote: str | None = None, branch: str | None = None,
           ref: str | None = None, *, automatic: bool = False) -> dict[str, str]:
    """Freeze a single destination, following the upstream unless explicitly selected.

    A branch with no upstream retains the original manual origin
    workflow. Automatic publication infers only a same-name upstream with
    unambiguous push settings. A named remote and branch override inference.
    """
    if any(value is not None and (not isinstance(value, str) or not value.strip())
           for value in (remote, branch, ref)):
        raise GitError('Publication target fields must be nonempty strings')
    if automatic and (remote is None) != (ref is None):
        raise GitError('Automatic publication requires both an explicit remote and ref or neither')
    current = _text(root, 'symbolic-ref', 'HEAD').removeprefix('refs/heads/')
    branch = branch or current
    if branch != current:
        raise GitError('Task branch must be the checked-out branch')
    if remote is None:
        upstream = _upstream(root, branch)
        if upstream:
            remote, upstream_ref = upstream
            ref = ref or upstream_ref
        elif not automatic and 'origin' in _text(root, 'remote').splitlines():
            remote = 'origin'
        else:
            raise GitError('Select a publication remote or configure the branch upstream')
        push_remote = (_text(root, 'config', '--get', f'branch.{branch}.pushRemote', allowed_exit=(0, 1))
                       or _text(root, 'config', '--get', 'remote.pushDefault', allowed_exit=(0, 1)))
        if push_remote and push_remote != remote:
            raise GitError('Push remote differs from upstream. Select the remote and ref explicitly')
        if automatic:
            push_mode = _text(root, 'config', '--get', 'push.default', allowed_exit=(0, 1)).casefold()
            custom_push = _run(root, 'config', '--get-all', f'remote.{remote}.push', allowed_exit=(0, 1))
            if (ref != f'refs/heads/{branch}' or custom_push
                    or push_mode not in ('', 'simple', 'current', 'upstream', 'tracking')):
                raise GitError('Automatic publication needs an explicit remote and ref for these push settings')
    if not remote or remote.startswith('-') or remote == '.':
        raise GitError('Publication requires a named remote')
    urls = _text(root, 'remote', 'get-url', '--push', '--all', '--', remote).splitlines()
    if len(urls) != 1:
        raise GitError('Publication requires exactly one push URL')
    parsed_url = urlsplit(urls[0])
    if parsed_url.scheme.lower() in ('http', 'https') and (
            parsed_url.username is not None or parsed_url.password is not None):
        raise GitError('HTTP remote credentials must use a credential helper, not URL userinfo')
    ref = ref or f'refs/heads/{branch}'
    if not ref.startswith('refs/heads/'):
        raise GitError('Publication target must be a branch')
    _run(root, 'check-ref-format', ref)
    return {'branch': branch, 'remote': remote, 'ref': ref, 'url': urls[0]}


def _target_current(root: str | Path, frozen: dict[str, str]) -> None:
    if target(root, frozen['remote'], frozen['branch'], frozen['ref']) != frozen:
        raise GitError('Branch or remote push URL changed since task creation')


def _pull_upstream(root: Path, *, allow_local: bool = False) -> tuple[str, str, str, str] | None:
    """Resolve one GitHub upstream, or a registered owner's local bare remote."""
    branch = _text(root, 'symbolic-ref', '--quiet', 'HEAD', allowed_exit=(0, 1))
    if not branch.startswith('refs/heads/'):
        return None
    # for-each-ref exposes only the first merge ref of a multi-ref branch.
    # Require the same unique upstream used by doctor and tracked publication.
    try:
        configured = _upstream(root, branch.removeprefix('refs/heads/'))
    except GitError:
        return None
    if configured is None:
        return None
    fields = _text(root, 'for-each-ref', '--format=%(upstream:remotename)%00'
                   '%(upstream:remoteref)%00%(upstream)', '--', branch).split('\0')
    if len(fields) != 3:
        return None
    remote, ref, tracking = fields
    if (configured != (remote, ref)
            or tracking != f'refs/remotes/{remote}/{ref.removeprefix("refs/heads/")}'):
        return None
    if _text(root, 'symbolic-ref', '--quiet', tracking, allowed_exit=(0, 1)):
        return None
    url = _text(root, 'remote', 'get-url', '--all', '--', remote)
    if not re.fullmatch(r'(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)'
                        r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?', url):
        local = Path(url)
        if (not allow_local or not local.is_absolute() or '\n' in url or not local.is_dir()
                or local.resolve() != local or _text(local, 'rev-parse', '--is-bare-repository') != 'true'):
            return None
    if _text(root, 'ls-remote', '--get-url', url) != url:
        return None
    return branch, ref, tracking, url


def _pull_skip_reason(root: Path, tasks: list[dict[str, Any]]) -> str | None:
    """Check worktree state and reservations shared by this repository's worktrees."""
    worktrees = {os.fsdecode(field[9:]) for field in
                 _run(root, 'worktree', 'list', '--porcelain', '-z').split(b'\0')
                 if field.startswith(b'worktree ')}
    if any(task['status'] != 'closed' and task['root'] in worktrees for task in tasks):
        return 'An unfinished Constellation task owns this repository'
    git_dir = _git_dir(root)
    if any((git_dir / name).exists() for name in (
            'index.lock', 'MERGE_HEAD', 'MERGE_AUTOSTASH', 'REVERT_HEAD', 'CHERRY_PICK_HEAD',
            'BISECT_START', 'sequencer', 'rebase-apply', 'rebase-merge')):
        return 'A Git operation is in progress'
    if _run(root, '--no-optional-locks', 'status', '--porcelain=v1', '-z',
            '--untracked-files=normal', '--ignore-submodules=none'):
        return 'The worktree or index contains local changes'
    return None


def pull(store: Any, root: str | Path) -> dict[str, str]:
    """Fast-forward an explicitly selected clean owner to its upstream.

    Args:
        store: Shared Constellation ledger used to serialize with task creation.
        root: Exact native project or Git repository inside the registered GitHub workspace.

    Returns:
        A status of updated, up_to_date, ahead or skipped and the applicable
        commit IDs or reason. A fetch can refresh the single upstream tracking ref.

    Raises:
        GitError: Git cannot read, fetch or integrate the selected upstream.
    """
    from .projects import load_projects
    from .state import ENGIE_LEDGER, SOURCE, Store

    root = Path(root).resolve()
    projects = load_projects(SOURCE, state_dir=store.root)
    selected = next((row for row in projects if Path(row['root']) == root), None)
    in_workspace = any(row.get('id') == 'workspace' and root.is_relative_to(row['root'])
                       for row in projects)
    if ((selected is None and not in_workspace)
            or (selected is not None and selected.get('management') != 'native')):
        return {'status': 'skipped', 'reason': 'Select a local GitHub workspace or native project owner'}
    if (not (root / '.git').is_dir() or (root / '.git').is_symlink()
            or _git_dir(root) != root / '.git'
            or Path(_text(root, 'rev-parse', '--show-toplevel')).resolve() != root):
        return {'status': 'skipped', 'reason': 'Select the exact, primary Git worktree'}

    # No task state is written and no private ledger is consulted to find out
    # whether there is even a change to integrate. Recheck before merging.
    reason = _pull_skip_reason(root, store.list_tasks())
    if reason:
        return {'status': 'skipped', 'reason': reason}
    upstream = _pull_upstream(root, allow_local=selected is not None)
    if upstream is None:
        return {'status': 'skipped', 'reason': 'Select one GitHub upstream or a registered owner with a local bare remote'}
    branch, ref, tracking, url = upstream
    before = _text(root, 'rev-parse', '--verify', 'HEAD')
    after = remote_sha(root, {'url': url, 'ref': ref})
    if after is None:
        return {'status': 'skipped', 'reason': 'The upstream branch is absent'}
    if before == after:
        return {'status': 'up_to_date', 'head': before}
    _run(root, 'fetch', '--no-tags', '--no-prune', '--no-prune-tags', '--refmap=',
         '--no-write-fetch-head', '--no-recurse-submodules', '--no-auto-maintenance',
         '--', url, f'{after}:{tracking}')
    base = _text(root, 'merge-base', before, after, allowed_exit=(0, 1))
    if base == after:
        return {'status': 'ahead', 'head': before}
    if base != before:
        return {'status': 'skipped', 'reason': 'Local and upstream history have diverged'}
    changed = _run(root, 'diff', '--no-renames', '--name-only', '-z', before, after, '--')
    paths = [os.fsdecode(name) for name in changed.split(b'\0') if name]
    changes_ignore_rules = False
    if selected and selected.get('id') == 'omaros':
        # Never import ledger entries, including when local capture has yet to
        # start. An ignore file at any level can expose existing local entries.
        ledger = ENGIE_LEDGER.as_posix().casefold()
        ancestors = {parent.as_posix().casefold() for parent in ENGIE_LEDGER.parents}
        ignore_files = {(parent / '.gitignore').as_posix().casefold()
                        for parent in (ENGIE_LEDGER, *ENGIE_LEDGER.parents)}
        for changed_name in paths:
            name = changed_name.casefold()
            if name == ledger or name.startswith(ledger + '/') or name in ancestors:
                return {'status': 'skipped', 'reason': 'Review incoming paths affecting the private ledger'}
            changes_ignore_rules |= name in ignore_files
        if changes_ignore_rules and (root / ENGIE_LEDGER).exists():
            return {'status': 'skipped', 'reason': 'Review incoming ignore rules for the private ledger'}
    if not store.root.exists():
        store = Store(store.root)
    with store._begin_locked(root, paths) as peers:
        if changes_ignore_rules and (root / ENGIE_LEDGER).exists():
            return {'status': 'skipped', 'reason': 'Review incoming ignore rules for the private ledger'}
        reason = _pull_skip_reason(root, store.list_tasks() + peers)
        if reason:
            return {'status': 'skipped', 'reason': reason}
        if (_pull_upstream(root, allow_local=selected is not None) != upstream
                or _text(root, 'rev-parse', '--verify', 'HEAD') != before):
            return {'status': 'skipped', 'reason': 'The checkout or upstream changed during fetch'}
        entries = _run(root, 'ls-files', '-v', '-z')
        if any(entry.startswith(b'S ') or entry[:1].islower() for entry in entries.split(b'\0')):
            return {'status': 'skipped', 'reason': 'The index hides worktree changes'}
        for name in paths:
            path = root / name
            if any((parent / '.git').exists() for parent in (path, *path.parents)
                   if root in parent.parents):
                return {'status': 'skipped', 'reason': 'Incoming paths intersect a nested Git owner'}
        _run(root, '-c', 'submodule.recurse=false', 'merge', '--ff-only', '--no-autostash',
             '--no-overwrite-ignore', '--no-squash', '--', after)
        if _text(root, 'rev-parse', '--verify', branch) != after:
            raise GitError('Fast-forward could not be verified on the selected branch')
        return {'status': 'updated', 'before': before, 'after': after}


def _paths(root: Path, paths: list[str],
           policy: dict[str, Any] | None = None) -> list[str]:
    """Use the contract's literal-path validator for publication snapshots."""
    from .state import StateError, validate_paths
    if not paths or len(paths) != len(set(paths)):
        raise GitError('Scope must contain distinct exact paths')
    try:
        return list(validate_paths(root, {name: 'scope' for name in paths}, policy))
    except StateError as exc:
        raise GitError(str(exc)) from exc


def _staged(root: str | Path, index: Path | None = None, *, content_only: bool = False) -> set[str]:
    """List staged changes, excluding intent-only placeholders for adoption."""
    visibility = ['--ita-invisible-in-index'] if content_only else []
    return {p.decode('utf-8', 'surrogateescape') for p in
            _run(root, 'diff', '--cached', *visibility, '--name-only', '-z', '--no-renames',
                 index=index).split(b'\0') if p}


def _index_entries(root: str | Path, index: Path | None = None) -> dict[str, list[str]]:
    """Read index modes, object IDs and stages without reading their blobs."""
    result: dict[str, list[str]] = {}
    records = _run(root, 'ls-files', '--stage', '-z', index=index).split(b'\0')
    for record in records:
        if not record:
            continue
        metadata, raw_name = record.split(b'\t', 1)
        name = raw_name.decode('utf-8', 'surrogateescape')
        result.setdefault(name, []).append(metadata.decode('ascii'))
    return result


def _index_snapshot(root: str | Path, paths: list[str]) -> dict[str, list[str]]:
    """Bind selected index entries, including an explicit absence or deletion."""
    entries = _index_entries(root)
    return {name: entries.get(name, []) for name in sorted(set(paths))}


def _path_input(paths: list[str]) -> bytes:
    """Encode exact names for Git's NUL-delimited stdin path interfaces."""
    return b''.join(name.encode('utf-8', 'surrogateescape') + b'\0' for name in paths)


def _tree_entries(root: str | Path, tree: str) -> dict[str, bytes]:
    """Read tree entry modes and object IDs without opening file contents."""
    result: dict[str, bytes] = {}
    for record in _run(root, 'ls-tree', '-r', '-z', tree).split(b'\0'):
        if record:
            metadata, raw_name = record.split(b'\t', 1)
            mode, _kind, object_id = metadata.split(b' ')
            name = raw_name.decode('utf-8', 'surrogateescape')
            if name in result:
                raise GitError('Git tree contains duplicate paths')
            result[name] = mode + b' ' + object_id
    return result


def _reset_index_paths(root: str | Path, tree: str, paths: list[str], index: Path) -> None:
    """Replace owned index entries from a reviewed tree, preserving other entries.

    Index-info input avoids command-line limits for large cleanup contracts and
    never refreshes or follows a removed private worktree path.
    """
    entries = _tree_entries(root, tree)
    encoded = {name: name.encode('utf-8', 'surrogateescape') for name in paths}
    # Remove all owned entries first: a new link can replace an old directory
    # only after its explicitly owned descendant entries have been removed.
    records = [b'0 ' + b'0' * len(tree) + b'\t' + encoded[name] + b'\0' for name in paths]
    records.extend(entries[name] + b'\t' + encoded[name] + b'\0'
                   for name in paths if name in entries)
    _run(root, 'update-index', '-z', '--index-info', data=b''.join(records), index=index)


def _worktree_snapshot(root: str | Path, paths: list[str],
                       policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Bind owned files or literal links without reading explicitly removed data.

    Removal entries describe an index-only effect; their local files, if any,
    are outside the publication and are deliberately neither opened nor hashed.

    Args:
        root: Exact Git owner root.
        paths: Exact owned file, removal or declared leaf-link paths.
        policy: Validated publication capabilities governing these paths.

    Returns:
        Regular-file hashes and modes, literal link targets, deletion markers,
        or index-only removal markers for the exact scope.
    """
    root = Path(root).resolve()
    names = _paths(root, paths, policy)
    removed = set((policy or {}).get('remove_paths', []))
    result: dict[str, Any] = {}
    for name in names:
        if name in removed:
            result[name] = {'remove_from_index': True}
            continue
        path = root / name
        if path.is_symlink():
            result[name] = {'symlink_target': os.readlink(path), 'mode': 0o120000}
            continue
        if not path.exists():
            result[name] = None
            continue
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode):
            raise GitError('Scope requires regular files or explicit deletions')
        result[name] = {'sha256': _file_hash(path), 'mode': stat.S_IMODE(metadata.st_mode)}
    return result


AMBIGUOUS_COMPONENTS = frozenset({'private', 'sessions'})
DEFAULT_PRIVATE = frozenset({'conversations', 'conversation_archives',
                             'transcripts', 'secrets', '.env', 'auth.json',
                             'rollouts', 'daemon_logs', 'sync_state',
                             '.sync_state', 'turn_states', 'archived_sessions',
                             'credentials.json', '.netrc', 'id_rsa', 'id_ed25519',
                             '.playwright-mcp'})


def private_reason(path: str, policy: dict[str, Any] | None = None) -> str | None:
    """Explain the first applicable tracked-publication restriction by category.

    Only an ambiguous directory name can be disambiguated by the owner.
    A reviewed source path never overrides credentials, runtime data, or an
    explicit project restriction. No file contents are read.
    """
    policy = policy or {}
    parts = PurePosixPath(path).parts
    lowered = {p.casefold() for p in parts}
    if lowered & DEFAULT_PRIVATE:
        return 'protected_component'
    folded_path = path.casefold()
    name = parts[-1].casefold() if parts else ''
    # These identify runtime/private material even when it was force-added or
    # later deleted. Source scripts such as conversations_sync_daemon.py remain
    # ordinary code: classify the data suffix, not merely the word 'daemon'.
    if any(part.casefold().endswith('_conversations') for part in parts):
        return 'conversation_archive'
    if ((name.startswith('.env.') and name != '.env.example') or name.endswith(('.key', '.pem'))
            or name.startswith('rollout-')
            or ('_daemon.' in name and name.endswith(('.json', '.jsonl', '.sqlite', '.db', '.log', '.err')))
            or ('_daemon.log' in name)
            or ('conversation' in name and name.endswith(('.json', '.jsonl', '.log')))):
        return 'runtime_or_secret'
    if any(folded_path == prefix or folded_path.startswith(prefix + '/')
           for prefix in ('.claude/cache', '.claude/logs', '.codex/cache', '.codex/logs')):
        return 'runtime_or_secret'
    if 'sessions' in lowered and lowered.intersection({'.codex', '.claude', '.copilot'}):
        return 'runtime_or_secret'
    if lowered.intersection(p.casefold() for p in policy.get('private_components', [])):
        return 'project_component'
    for prefix in policy.get('private_prefixes', []):
        prefix = prefix.casefold().rstrip('/')
        if folded_path == prefix or folded_path.startswith(prefix + '/'):
            return 'project_prefix'
    for pattern in policy.get('private_patterns', []):
        if (fnmatch.fnmatchcase(folded_path, pattern.casefold())
                or fnmatch.fnmatchcase('/' + folded_path, pattern.casefold())):
            return 'project_pattern'
    if lowered & AMBIGUOUS_COMPONENTS and path not in policy.get('source_paths', ()):
        return 'ambiguous_name'
    return None


def private_path(path: str, policy: dict[str, Any] | None = None) -> bool:
    """Check the tracked policy, independently of Git ignore rules or remote visibility."""
    return private_reason(path, policy) is not None


def require_publishable_paths(paths: Sequence[str], policy: dict[str, Any]) -> None:
    """Reject an ineligible tracked path before reserving it or reading its bytes."""
    removed = set(policy.get('remove_paths', []))
    for path in paths:
        if path not in removed and (reason := private_reason(path, policy)):
            raise GitError(f'Private paths cannot enter a publication candidate ({reason}). '
                           'Use doctor ROOT PATH to inspect the rule without opening the file')


def _configured_pre_commit(root: Path) -> bool:
    """Detect pre-commit commands configured through recent Git versions."""
    entries = _run(root, 'config', '--null', '--get-regexp',
                   r'^hook\..+\.(event|enabled)$', allowed_exit=(0, 1))
    pre_commit: set[bytes] = set()
    disabled: set[bytes] = set()
    for record in entries.split(b'\0'):
        key, separator, value = record.partition(b'\n')
        name, _, property_name = key.rpartition(b'.')
        if property_name == b'event':
            if not separator:
                raise GitError('A configured Git hook is missing its event value')
            if value == b'pre-commit':
                pre_commit.add(name)
            elif not value:
                pre_commit.discard(name)
        elif property_name == b'enabled':
            if separator and value.lower() in {b'', b'false', b'no', b'off', b'0'}:
                disabled.add(name)
            else:
                disabled.discard(name)
    return bool(pre_commit - disabled)


def _retained_hooks(root: Path, policy: dict[str, Any], event: str) -> list[Path]:
    """List the project's declared executables, excluding the forwarding hook."""
    paths = [root / name for name in policy.get(event.replace('-', '_') + '_hooks', [])]
    chain = policy.get('preserve_git_hook_chain') or []
    if isinstance(chain, str):
        chain = [chain]
    for directory in chain:
        hook = root / directory / event
        if hook.exists():
            paths.append(hook)
    canonical = LEGACY_HOOKS / event
    return [path for path in dict.fromkeys(paths) if path.resolve() != canonical]


def _guard_paths(root: str | Path, policy: dict[str, Any], event: str) -> list[Path]:
    root = Path(root)
    retained = _retained_hooks(root, policy, event)
    if event == 'pre-commit':
        canonical = LEGACY_HOOKS / event
        # commit-tree bypasses the native commit event. Never omit a current
        # project validator simply because installation left its hooks intact.
        if _configured_pre_commit(root):
            raise GitError('Configure Git pre-commit validation as a retained executable path before publishing')
        hook_path = _run(root, 'rev-parse', '--git-path', 'hooks/pre-commit')
        hook_path = hook_path.removesuffix(b'\n')
        if IS_WINDOWS:
            hook_path = hook_path.removesuffix(b'\r')
        hook = root / os.fsdecode(hook_path)
        alternatives = [hook, hook.with_name(hook.name + '.exe')] if IS_WINDOWS else [hook]
        for path in alternatives:
            # macOS may report /tmp while the source is under /private/tmp.
            # Match the shared directory without resolving the hook leaf.
            shared = (path if IS_WINDOWS else path.parent.resolve() / path.name) == canonical
            if shared and is_reparse(path):
                raise GitError('Active Constellation pre-commit hook must be a regular file')
            try:
                regular = stat.S_ISREG(path.stat().st_mode)
            except (FileNotFoundError, NotADirectoryError):
                continue
            if not regular or not IS_WINDOWS and not os.access(path, os.X_OK):
                continue
            if not shared and path not in retained:
                raise GitError(f'Active Git pre-commit validator must be retained and reviewed: {path}')
            break
    return retained


def _guard_command(root: str | Path, executable: Path) -> list[str]:
    """Resolve one preserved project hook to its platform interpreter.

    Executables on Unix run directly. With Git for Windows, run PE executables
    directly and use Git's own shell for the supported hook shebangs.
    """
    if not executable.is_absolute() or not executable.is_file():
        raise GitError('Preserved project guard is unavailable')
    if not IS_WINDOWS:
        if not os.access(executable, os.X_OK):
            raise GitError('Preserved project guard must be executable')
        return [str(executable)]
    validate_windows_lookup(executable)
    if executable.suffix.casefold() == '.exe':
        return [str(executable)]
    with executable.open('rb') as hook:
        shebang = hook.readline(256).rstrip(b'\r\n')
    interpreters = {
        b'#!/bin/sh': 'sh.exe',
        b'#!/usr/bin/env sh': 'sh.exe',
        b'#!/bin/bash': 'bash.exe',
        b'#!/usr/bin/env bash': 'bash.exe',
    }
    selected = interpreters.get(shebang)
    if selected is None:
        raise GitError('Windows preserved guards need an .exe or a supported Git shell shebang')
    git_exec = Path(_text(root, '--exec-path'))
    if not git_exec.is_absolute() or len(git_exec.parents) < 3:
        raise GitError('Cannot locate Git for Windows to run a preserved guard')
    shell = git_exec.parents[2] / 'bin' / selected
    validate_windows_lookup(shell)
    if not shell.is_file():
        raise GitError('Git for Windows shell is unavailable for a preserved guard')
    return [str(shell), executable.as_posix()]


@contextlib.contextmanager
def _temporary_index(root: str | Path, initial: Path | None = None) -> Iterator[Path]:
    fd, name = tempfile.mkstemp(prefix='constellation-index-', dir=_git_dir(root))
    os.close(fd)
    path = Path(name)
    path.unlink()
    try:
        if initial is not None and initial.exists():
            shutil.copyfile(initial, path)
        yield path
    finally:
        path.unlink(missing_ok=True)
        Path(str(path) + '.lock').unlink(missing_ok=True)


def candidate(root: str | Path, paths: list[str], target: dict[str, str],
              policy: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the exact reviewed worktree scope without changing real staging.

    Explicit policy lists can adopt owned staging, publish literal leaf links,
    or remove tracked entries while retaining their local data. Adopted staging
    is fingerprinted, but current worktree bytes remain the publication source.
    The default contract continues to reject overlap with existing staging.

    Args:
        root: Exact Git owner root.
        paths: Complete literal scope, including replaced descendants.
        target: Frozen remote, branch and destination ref.
        policy: Project restrictions and explicit publication capabilities.

    Returns:
        The exact parent, candidate tree, snapshots and their fingerprint.

    Raises:
        GitError: Scope, current data, staging, destination or privacy violates
            the declared contract. The real index remains untouched.
    """
    from .state import effective_policy
    root = Path(root).resolve()
    policy = effective_policy(root, policy)
    paths = _paths(root, paths, policy)
    removed = set(policy.get('remove_paths', []))
    adopted = policy.get('adopt_staged_paths', [])
    adopted_names = set(adopted)
    _target_current(root, target)
    if any((_git_dir(root) / name).exists() for name in
           ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply')):
        raise GitError('Complete the existing Git operation before publication')
    scoped_index = _index_snapshot(root, paths)
    if any(entry.rsplit(' ', 1)[-1] != '0'
           for entries in scoped_index.values() for entry in entries):
        raise GitError('Resolve unmerged scoped index entries before publication')
    staged = _staged(root) & set(paths)
    if staged - adopted_names:
        raise GitError('Scope overlaps already staged work')
    require_publishable_paths(paths, policy)
    parent = _text(root, 'rev-parse', 'HEAD')
    parent_entries = _tree_entries(root, parent)
    for name in paths:
        if name in removed:
            continue
        if (parent_entries.get(name, b'').startswith(b'160000 ')
                or any(entry.startswith('160000 ') for entry in scoped_index[name])):
            raise GitError('Gitlinks may only be removed from this Git owner')
    adopted_index = {name: scoped_index[name] for name in sorted(adopted)}
    worktree = _worktree_snapshot(root, paths, policy)
    with _temporary_index(root) as index:
        _run(root, 'read-tree', parent, index=index)
        if removed:
            _run(root, 'update-index', '--force-remove', '-z', '--stdin',
                 data=_path_input(sorted(removed)), index=index)
        added = [name for name in paths if name not in removed
                 and (worktree[name] is not None or name in parent_entries)]
        # A declaration alone cannot opt an ignored file into the index.
        # A staged deletion or intent to add has no staged content to adopt.
        adopted_content = ({name for name in staged if scoped_index[name]} & _staged(root, content_only=True)
                           if staged else set())
        ordinary = [name for name in added if name not in adopted_content]
        if ordinary:
            _run(root, 'add', '--all', '--pathspec-from-file=-', '--pathspec-file-nul',
                 data=_path_input(ordinary), index=index)
        adopted_files = [name for name in added if name in adopted_content]
        if adopted_files:
            # Existing staging is an explicit adoption contract, including
            # files deliberately staged despite an ignore rule. Only those
            # exact names may bypass ignore matching in the isolated index.
            _run(root, 'add', '--all', '--force', '--pathspec-from-file=-', '--pathspec-file-nul',
                 data=_path_input(adopted_files), index=index)
        tree = _text(root, 'write-tree', index=index)
    changed = {name.decode('utf-8', 'surrogateescape') for name in _run(
        root, 'diff-tree', '--no-commit-id', '--name-only', '-r', '--no-renames', '-z',
        parent, tree).split(b'\0') if name}
    if changed - set(paths):
        raise GitError('Candidate changes undeclared paths; include replaced descendants in scope')
    # The candidate inherits untouched entries from HEAD. Push checks them
    # separately against the destination, which can differ from local HEAD.
    if (_text(root, 'rev-parse', 'HEAD') != parent
            or _worktree_snapshot(root, paths, policy) != worktree
            or (adopted and _index_snapshot(root, adopted) != adopted_index)):
        raise GitError('HEAD, scoped bytes or adopted staging changed while preparing candidate; retry')
    value = {'root': str(root), 'paths': paths, 'parent': parent, 'tree': tree,
             'target': target, 'policy': policy or {}, 'worktree': worktree}
    if adopted:
        value['adopted_index'] = adopted_index
    value['guard_hashes'] = {str(path): _file_hash(path) for event in ('pre-commit', 'pre-push')
                             for path in _guard_paths(root, policy or {}, event)}
    value['fingerprint'] = _digest(value)
    return value


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    secure_mkdir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.intent-')
    temporary = Path(tmp)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        replace_ledger_record(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextlib.contextmanager
def _index_lock(root: str | Path) -> Iterator[tuple[Path, Path]]:
    index = _git_dir(root) / 'index'
    lock = Path(str(index) + '.lock')
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise GitError('Git index is busy; retry after its owner finishes') from exc
    os.close(fd)
    try:
        yield index, lock
    finally:
        lock.unlink(missing_ok=True)


def _journal_path(root: str | Path, task_id: str) -> Path:
    # Hash IDs so task labels never become filesystem paths.
    return _git_dir(root) / 'constellation' / 'publication' / (_digest(task_id) + '.json')


def _pending_intent(path: Path, publication: dict[str, Any]) -> bool:
    """Distinguish interrupted work from the verified intent of a follow-up."""
    if not path.exists():
        return False
    if publication.get('status') == 'verified_local_changes':
        intent = json.loads(read_ledger_record(path))
        return intent.get('phase') != 'verified' or intent.get('commit') != publication.get('commit')
    return True


def _preserve_index(root: str | Path, index: Path, task_id: str) -> dict[str, str]:
    """Retain the original index and its staged objects before adopting staging.

    The private index copy preserves stage metadata. A local tree ref keeps the
    referenced blobs reachable through garbage collection; it is never a push
    destination. Neither operation opens the worktree files represented there.

    Args:
        root: Exact Git owner root, with its real index lock already held.
        index: The unchanged original index being adopted.
        task_id: Native ledger task owning this publication.

    Returns:
        Private backup path and hash, preservation tree and local ref.

    Raises:
        GitError: Existing recovery data differs or staging cannot be safely
            preserved. No branch or worktree file has been changed.
    """
    original_hash = _file_hash(index)
    journal = _journal_path(root, task_id)
    secure_mkdir(journal.parent)
    backup = journal.with_name(journal.stem + '.original-' + original_hash + '.index')
    if backup.exists():
        if _file_hash(backup) != original_hash:
            raise GitError('Original index recovery copy changed; inspect before publication')
    else:
        shutil.copyfile(index, backup)
        with backup.open('rb+') as stream:
            os.fsync(stream.fileno())
    # Build the preservation tree from another index so write-tree cannot
    # refresh the real index or contend with its already-held lock.
    with _temporary_index(root, backup) as original:
        tree = _text(root, 'write-tree', index=original)
    reference = 'refs/constellation/index-backups/' + _digest(task_id) + '/' + original_hash
    _run(root, 'update-ref', reference, tree)
    if _file_hash(index) != original_hash:
        raise GitError('Original index changed while preserving adopted staging')
    return {'path': str(backup), 'sha256': original_hash, 'tree': tree, 'ref': reference}


def _project_guards(root: str | Path, tree: str, policy: dict[str, Any]) -> None:
    """Run preserved project validators against the exact candidate index.

    The publication policy names the validators that the plumbing commit
    must invoke. They may inspect the worktree and must preserve staged bytes.
    """
    hooks = _guard_paths(root, policy, 'pre-commit')
    if not hooks:
        return
    with _temporary_index(root) as index:
        _run(root, 'read-tree', tree, index=index)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env['GIT_INDEX_FILE'] = str(index)
        for name in hooks:
            argv = _guard_command(root, name)
            try:
                result = subprocess.run(argv, cwd=root, env=env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        timeout=120, check=False)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise GitError('Preserved project guard failed or timed out') from exc
            if result.returncode or _text(root, 'write-tree', index=index) != tree:
                raise GitError('Preserved project guard rejected or changed the candidate')


def _require_resolved_peer_publications(store: Any, task: dict[str, Any]) -> None:
    """Keep each branch and destination available for its unfinished publication."""
    root, frozen = task['root'], task['target']
    for peer in store.list_tasks():
        if (peer['id'] == task['id'] or peer['status'] != 'open'
                or peer.get('mode', 'publish') != 'publish'):
            continue
        peer_root, target = peer['root'], peer['target']
        same_branch = peer_root == root and target['branch'] == frozen['branch']
        same_destination = (target['url'], target['ref']) == (frozen['url'], frozen['ref'])
        if not (same_branch or same_destination):
            continue
        peer_id = peer['id']
        if peer.get('publication', {}).get('commit') or _journal_path(peer_root, peer_id).exists():
            raise GitError(f'Task {peer_id} has an unresolved publication. Resume it with publish {peer_id}')


def commit(store: Any, task_id: str, message: str | None) -> str:
    """Commit reviewed bytes while preserving foreign staging, with crash intent.

    Use the contract message when none is supplied. The store lock serializes
    task updates, Git's index lock protects staging, and update-ref compares the
    old head. A durable intent and prepared new index precede the ref change.
    ``recover`` completes a crash between ref and index.
    """
    from .state import fingerprint, ready

    with store.locked(task_id) as task:
        if task.get('mode', 'publish') != 'publish':
            raise GitError('A local task cannot publish')
        previous = task.get('publication', {})
        continuation = previous.get('status') == 'verified_local_changes'
        if previous.get('commit') and not continuation:
            raise _RecordedPublication('Task already has a commit. Use push or recover')
        if task['status'] != 'open':
            raise GitError('Commit requires an open publication task')
        root = task['root']
        journal_path = _journal_path(root, task_id)
        if _pending_intent(journal_path, previous):
            raise _RecordedPublication('Publication intent already exists. Recover it first')
        contract_message = task.get('publication_message')
        if message is None:
            message = contract_message
        elif contract_message is not None and message != contract_message:
            raise GitError('Commit message differs from the publication contract')
        if not isinstance(message, str) or not message.strip() or '\0' in message:
            raise GitError('A nonempty commit message is required')
        _require_resolved_peer_publications(store, task)
        ready(task)
        if continuation and (_text(root, 'rev-parse', 'HEAD') != previous['commit']
                             or remote_sha(root, task['target']) != previous['commit']):
            raise GitError('Continuation requires the previously verified commit at HEAD and remote')
        with _index_lock(root) as (index, lock):
            current = candidate(root, task['paths'], task['target'], task.get('policy'))
            if current['tree'] == _text(root, 'rev-parse', 'HEAD^{tree}'):
                raise GitError('No scoped changes to commit')
            _project_guards(root, current['tree'], current['policy'])
            # Re-evaluate ready after acquiring index lock and building the tree.
            expected = fingerprint(task, current)
            if ready(task) != expected:
                raise GitError('Candidate changed during publication')
            index_backup = (_preserve_index(root, index, task_id)
                            if _staged(root) & set(task['paths']) else None)
            sha = _text(root, 'commit-tree', current['tree'], '-p', current['parent'],
                        data=(message.rstrip() + '\n').encode())
            prepared = journal_path.with_suffix('.index')
            secure_mkdir(prepared.parent)
            original_entries = _index_entries(root, index)
            with _temporary_index(root, index) as replacement:
                _reset_index_paths(root, current['tree'], task['paths'], replacement)
                replacement_entries = _index_entries(root, replacement)
                foreign = (set(original_entries) | set(replacement_entries)) - set(task['paths'])
                if any(original_entries.get(name) != replacement_entries.get(name) for name in foreign):
                    raise GitError('Preparing the owned index would change foreign staging')
                shutil.copyfile(replacement, prepared)
            intent = {'task': task_id, 'phase': 'commit_pending', 'candidate': current,
                      'commit': sha, 'old_index': _file_hash(index),
                      'new_index': _file_hash(prepared), 'evidence': _publication_evidence(task),
                      'evidence_snapshot': copy.deepcopy({'checks': task['checks'], 'reviews': task['reviews']})}
            if index_backup:
                intent['index_backup'] = index_backup
            if continuation:
                history = task.setdefault('publications', [])
                if not any(item['commit'] == previous['commit'] for item in history):
                    history.append(dict(previous))
                # Keep the verified receipt before replacing the latest intent.
                store.save_locked(task)
            _atomic_json(journal_path, intent)
            _run(root, 'update-ref', f"refs/heads/{task['target']['branch']}", sha, current['parent'])
            shutil.copyfile(prepared, lock)
            os.replace(lock, index)
            intent['phase'] = 'committed'
            _atomic_json(journal_path, intent)
            task['publication'] = {'commit': sha, 'parent': current['parent'],
                                   'tree': current['tree'], 'guard_hashes': current['guard_hashes'],
                                   'worktree': current['worktree'], 'evidence': intent['evidence'],
                                   'evidence_snapshot': intent['evidence_snapshot'],
                                   'status': 'committed'}
            if index_backup:
                task['publication']['index_backup'] = index_backup
            prepared.unlink(missing_ok=True)
            return sha


def _tasks(store: Any) -> list[dict[str, Any]]:
    """Read tasks through the public list method supplied by the store."""
    return store.list_tasks()


def _approved(store: Any, root: str | Path) -> dict[str, dict[str, Any]]:
    result = {}
    for task in _tasks(store):
        if task['root'] != str(Path(root).resolve()):
            continue
        for publication in task.get('publications', []):
            result[publication['commit']] = {**task, 'publication': publication, 'publication_current': False}
        publication = task.get('publication', {})
        if publication.get('commit'):
            result[publication['commit']] = {**task, 'publication_current': True}
    return result


def _publication_evidence(task: dict[str, Any]) -> str:
    return _digest({'checks': task['checks'], 'reviews': task['reviews']})


def _evidence_unchanged(task: dict[str, Any]) -> None:
    publication = task['publication']
    expected = publication.get('evidence')
    snapshot = publication.get('evidence_snapshot')
    if snapshot is not None and _digest(snapshot) != expected:
        raise GitError('Evidence changed after commit. The frozen snapshot does not match')
    if (snapshot is not None and task['status'] == 'closed'
            and publication.get('status') == 'verified'):
        return
    if expected != _publication_evidence(task):
        raise GitError('Evidence changed after commit. The frozen publication cannot be pushed')


def _closed_publication(task: dict[str, Any]) -> dict[str, Any] | None:
    """Return the frozen receipt of a closed task without consulting Git."""
    if task['status'] != 'closed':
        return None
    publication = task.get('publication', {})
    if publication.get('status') != 'verified' or not publication.get('commit'):
        raise GitError('A closed task has no verified publication')
    _evidence_unchanged(task)
    return publication


def _owned_local_changes(task: dict[str, Any]) -> bool:
    """Compare the task's literal worktree and staging with the published scope."""
    try:
        return (_worktree_snapshot(task['root'], task['paths'], task.get('policy'))
                != task['publication']['worktree']
                or bool(_staged(task['root']) & set(task['paths'])))
    except (GitError, OSError):
        return True


def _close_verified(store: Any, task: dict[str, Any]) -> None:
    """Close after the caller verifies delivery and evidence, if the scope is clean."""
    publication = task['publication']
    if _owned_local_changes(task):
        publication['status'] = 'verified_local_changes'
        task['status'] = 'open'
        store.save_locked(task)
        raise GitError('Remote SHA verified. Owned local changes remain. Run fresh checks, review and commit in this task')
    publication['status'] = 'verified'
    task['status'] = 'closed'


def _close_restored(store: Any, task: dict[str, Any], journal: Path, intent: dict[str, Any]) -> None:
    """Reconcile restored local files using a matching publication receipt."""
    publication = task['publication']
    candidate = intent.get('candidate', {})
    phase = intent.get('phase')
    if (phase not in ('committed', 'push_pending', 'verified') or intent.get('task') != task['id']
            or intent.get('commit') != publication['commit']
            or candidate.get('target') != task['target'] or candidate.get('root') != task['root']
            or candidate.get('paths') != task['paths']
            or any(candidate.get(key) != publication.get(key)
                   for key in ('parent', 'tree', 'worktree', 'guard_hashes'))):
        raise GitError('Verified publication intent does not match the task receipt')
    snapshot = publication.get('evidence_snapshot')
    evidence = publication.get('evidence')
    if (intent.get('evidence') != evidence or intent.get('evidence_snapshot') != snapshot
            or (phase == 'verified' and (not isinstance(snapshot, dict) or _digest(snapshot) != evidence))):
        raise GitError('Evidence changed after commit. The publication journal does not match the frozen snapshot')
    if phase != 'verified':
        # Older versions could save the receipt before advancing the journal.
        _evidence_unchanged(task)
    if remote_sha(task['root'], task['target']) != publication['commit']:
        raise GitError('The previously verified commit is no longer at the frozen destination')
    if phase != 'verified':
        intent['phase'] = 'verified'
        _atomic_json(journal, intent)
    _close_verified(store, task)


def _outgoing(root: str | Path, local: str, remote: str) -> list[str]:
    graft_path = Path(_text(root, 'rev-parse', '--git-path', 'info/grafts'))
    if not graft_path.is_absolute():
        graft_path = Path(root) / graft_path
    if graft_path.exists() or _text(root, 'rev-parse', '--is-shallow-repository') == 'true':
        raise GitError('Outgoing validation requires complete history without grafts')
    args = ['rev-list', local]
    if remote.strip('0'):
        _run(root, 'cat-file', '-e', remote + '^{commit}')
        try:
            _run(root, 'merge-base', '--is-ancestor', remote, local)
        except GitError as exc:
            raise GitError('Non-fast-forward publication is forbidden') from exc
        args += ['--not', remote]
    return _text(root, *args).splitlines()


def check_outgoing(root: str | Path, local: str, remote: str,
                   policy: dict[str, Any] | None = None) -> list[str]:
    """Allow a private entry only if it already exists at the destination.

    Compare each outgoing commit with the observed destination tip, including
    intermediate commits whose private entries were deleted or reverted later.
    The path, mode and object ID must match. A new ref has an empty baseline.
    """
    commits = _outgoing(root, local, remote)
    for sha in commits:
        names: Iterator[str]
        if remote.strip('0'):
            # Compare each tree to the destination, not just to its parent.
            # Git can skip identical subtrees. Exclude only deletions, which
            # cannot introduce data. Mode changes and rename targets count.
            changed = _run(root, 'diff-tree', '--no-commit-id', '--name-only', '-r', '-z',
                           '--no-renames', '--ignore-submodules=none', '--diff-filter=d',
                           remote, sha, '--')
            names = (name.decode('utf-8', 'surrogateescape') for name in changed.split(b'\0') if name)
        else:
            names = iter(_tree_entries(root, sha))
        for path in names:
            if reason := private_reason(path, policy):
                raise GitError(f'Outgoing history contains a new or changed private path ({reason}, commit {sha[:12]})')
    return commits


def pre_push(root: str | Path, remote: str, url: str, lines: str, store: Any, *,
             transport_hook: Path | None = None) -> None:
    """Validate tracked ref updates and run the project's reviewed validators.

    Before transport, Git runs its active hook with its own ref stream.
    Run any additional validators required by the publication contract here.
    """
    from .state import effective_policy
    approved = _approved(store, root)
    updates = [line.split() for line in lines.splitlines() if line.strip()]
    if not updates:
        return
    preserved_hooks: set[Path] = set()
    for update in updates:
        if len(update) != 4:
            raise GitError('Malformed pre-push update')
        local_ref, sha, remote_ref, old = update
        if not sha.strip('0') or sha not in approved:
            raise GitError('Deletion or unreviewed commit publication is forbidden')
        task = approved[sha]
        if task.get('publication_current'):
            _evidence_unchanged(task)
        frozen = task['target']
        _target_current(root, frozen)
        if ((remote, url, remote_ref) != (frozen['remote'], frozen['url'], frozen['ref'])
                or local_ref not in (f"refs/heads/{frozen['branch']}", sha)):
            raise GitError('Push target differs from the reviewed destination')
        policy = effective_policy(root, task.get('policy'))
        preserved_hooks.update(_guard_paths(root, policy, 'pre-push'))
        outgoing = check_outgoing(root, sha, old, policy)
        if any(commit not in approved for commit in outgoing):
            raise GitError('Outgoing history includes commits without review records')
        for commit_sha in outgoing:
            record = approved[commit_sha]
            if record['target'] != frozen:
                raise GitError('Outgoing commit was approved for another destination')
            if _text(root, 'rev-parse', commit_sha + '^{tree}') != record['publication']['tree']:
                raise GitError('Publication record tree mismatch')
            current_guards = {str(path): _file_hash(path) for event in ('pre-commit', 'pre-push')
                              for path in _guard_paths(root, policy, event)}
            if record['publication'].get('guard_hashes', {}) != current_guards:
                raise GitError('Project guards changed after review')
    native = {transport_hook}
    if transport_hook == LEGACY_HOOKS / 'pre-push' and preserved_hooks:
        common = Path(_text(root, 'rev-parse', '--path-format=absolute', '--git-common-dir'))
        native = {hook.resolve() for hook in _legacy_project_hooks(Path(root), common, 'pre-push')}
    for hook in sorted(preserved_hooks):
        if hook.resolve() in native:
            continue
        argv = _guard_command(root, hook)
        env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        try:
            result = subprocess.run([*argv, remote, url], cwd=root, env=env,
                                    input=lines.encode('utf-8', 'surrogateescape'), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GitError('Preserved pre-push guard failed or timed out') from exc
        if result.returncode:
            raise GitError('Preserved pre-push guard rejected publication')


def _legacy_project_hooks(root: Path, common_dir: Path, event: str) -> list[Path]:
    """Find retained validators by the primary owner, including linked worktrees."""
    from .projects import load_projects

    projects = load_projects(LEGACY_HOOKS.parent)
    project = next((row for row in projects if Path(row['root']) / '.git' == common_dir), {})
    return _retained_hooks(root, project, event)


def _active_pre_push(root: Path) -> Path | None:
    """Find the executable Git will call with its actual remote and ref stream."""
    name = _run(root, 'rev-parse', '--path-format=absolute', '--git-path', 'hooks/pre-push')
    hook = Path(os.fsdecode(name.removesuffix(b'\n').removesuffix(b'\r')))
    candidates = (hook, hook.with_suffix('.exe')) if IS_WINDOWS else (hook,)
    return next((path.resolve() for path in candidates
                 if path.is_file() and (IS_WINDOWS or os.access(path, os.X_OK))), None)


def native_hook(root: Path, event: str, arguments: Sequence[str], updates: bytes | None) -> int:
    """Forward an ordinary Git event from an existing Constellation installation.

    Args:
        root: Git's working directory for this hook invocation.
        event: Either pre-commit or pre-push.
        arguments: Arguments supplied by Git, including the push remote and URL.
        updates: Original pre-push input, replayed byte for byte for each hook.
            A pre-commit hook inherits Git's standard input.

    Returns:
        Zero when all retained validators succeed, or the first failure status.
        Validators inherit Git's environment, including its selected index.
    """
    from .monitor_gate import allow_snapshot

    if event == 'pre-commit' and allow_snapshot(root):
        return 0  # The enrolled monitor has its own exact-index receipt.
    if event == 'pre-push':
        # A tracked transport binds the destination supplied by Git. Consume
        # the marker before forwarding to a validator that might call Git.
        expected = os.environ.pop(REVIEWED_PUSH_TARGET, None)
        if expected is not None and expected != _digest(list(arguments)):
            raise GitError('Git selected a different destination for the reviewed push')
    # A native caller may select a different owner with GIT_DIR or GIT_WORK_TREE.
    # Keep those Git variables when discovering the owner and running its hooks.
    common = subprocess.check_output([git_executable(project=root), 'rev-parse',
                                      '--path-format=absolute', '--git-common-dir'], cwd=root)
    common_dir = Path(os.fsdecode(common.removesuffix(b'\n').removesuffix(b'\r'))).resolve()
    for hook in _legacy_project_hooks(root, common_dir, event):
        command = _guard_command(root, hook)
        result = subprocess.run([*command, *arguments], cwd=root, input=updates, check=False)
        if result.returncode:
            return result.returncode if result.returncode > 0 else 128 - result.returncode
    return 0


def remote_sha(root: str | Path, frozen: dict[str, str]) -> str | None:
    """Read the exact destination ref from the frozen push URL."""
    output = _text(root, 'ls-remote', '--refs', frozen['url'], frozen['ref'])
    matches = [line.split()[0] for line in output.splitlines()
               if len(line.split()) == 2 and line.split()[1] == frozen['ref']]
    if len(matches) > 1:
        raise GitError('Ambiguous remote ref')
    return matches[0] if matches else None


def push(store: Any, task_id: str) -> str:
    """Push one frozen ref or return its existing verified SHA."""
    with store.locked(task_id) as task:
        if task.get('mode', 'publish') != 'publish':
            raise GitError('A local task cannot publish')
        if (closed := _closed_publication(task)) is not None:
            return closed['commit']
        root, frozen = task['root'], task['target']
        _target_current(root, frozen)
        pub = task.get('publication', {})
        sha = pub.get('commit')
        if not sha or _text(root, 'rev-parse', 'HEAD') != sha:
            raise GitError('Publish requires the task commit at HEAD')
        journal_path = _journal_path(root, task_id)
        intent = json.loads(read_ledger_record(journal_path))
        if intent.get('commit') != sha:
            raise GitError('Publication journal differs from the task commit. Recover it first')
        if pub.get('status') == 'verified_local_changes':
            _close_restored(store, task, journal_path, intent)
            return sha
        _evidence_unchanged(task)
        old = remote_sha(root, frozen)
        if old != sha:
            transport_hook = _active_pre_push(Path(root))
            pre_push(root, frozen['remote'], frozen['url'],
                     f"refs/heads/{frozen['branch']} {sha} {frozen['ref']} {old or '0' * len(sha)}\n",
                     store, transport_hook=transport_hook)
            pub.update(status='push_pending', remote_before=old)
            store.save_locked(task)
            intent.update(phase='push_pending', remote_before=old)
            _atomic_json(journal_path, intent)
            # pre_push proved old is an ancestor of the literal sha, or checked
            # its full history for a new branch. Bind that proof to the server's
            # ref transaction: a concurrent reset or deletion must stop the push.
            lease = f"--force-with-lease={frozen['ref']}:{old or ''}"
            _target_current(root, frozen)
            if _active_pre_push(Path(root)) != transport_hook:
                raise GitError('Git pre-push configuration changed during validation')
            expected = (_digest([frozen['remote'], frozen['url']])
                        if transport_hook == LEGACY_HOOKS / 'pre-push' else None)
            _run(root, 'push', '--no-follow-tags', lease, frozen['remote'],
                 f"{sha}:{frozen['ref']}", timeout=120, reviewed_push_target=expected)
            if remote_sha(root, frozen) != sha:
                raise GitError('Push returned without the expected remote SHA. Recover it first')
        intent['phase'] = 'verified'
        _atomic_json(journal_path, intent)
        _close_verified(store, task)
        return sha


def recover(store: Any, task_id: str) -> dict[str, Any]:
    """Reconcile commit/index and interrupted push without creating another commit."""
    with store.locked(task_id) as task:
        if task.get('mode', 'publish') != 'publish':
            raise GitError('A local task has no publication to recover')
        if (closed := _closed_publication(task)) is not None:
            return closed
        root, frozen = task['root'], task['target']
        _target_current(root, frozen)
        path = _journal_path(root, task_id)
        if not path.exists():
            raise GitError('No publication intent to recover')
        intent = json.loads(read_ledger_record(path))
        sha, candidate_value = intent['commit'], intent['candidate']
        head = _text(root, 'rev-parse', 'HEAD')
        if head != sha and not (intent['phase'] == 'commit_pending' and head == candidate_value['parent']):
            raise GitError('HEAD differs from interrupted commit; no changes made')
        previous = task.get('publication', {})
        if previous.get('status') == 'verified_local_changes' and previous.get('commit') == sha:
            _close_restored(store, task, path, intent)
            return previous
        if intent['phase'] == 'commit_pending':
            with _index_lock(root) as (index, lock):
                current = _file_hash(index)
                update_ref = head == candidate_value['parent']
                if update_ref:
                    from .state import fingerprint, ready
                    if current != intent['old_index'] or ready(task) != fingerprint(task, candidate_value):
                        raise GitError('Pre-commit interruption changed; inspect before recovery')
                replace_index = current == intent['old_index']
                if replace_index:
                    prepared = path.with_suffix('.index')
                    if _file_hash(prepared) != intent['new_index']:
                        raise GitError('Prepared recovery index is unavailable')
                    shutil.copyfile(prepared, lock)
                    if _file_hash(lock) != intent['new_index']:
                        raise GitError('Prepared recovery index changed while copying')
                elif current != intent['new_index']:
                    raise GitError('Index changed after interruption; preserve and inspect it')
                # Prepare the replacement under Git's lock before moving HEAD.
                if update_ref:
                    _run(root, 'update-ref', f"refs/heads/{frozen['branch']}", sha, head)
                if replace_index:
                    os.replace(lock, index)
            intent['phase'] = 'committed'
            _atomic_json(path, intent)
        task['publication'] = {'commit': sha, 'parent': candidate_value['parent'],
                               'tree': candidate_value['tree'],
                               'guard_hashes': candidate_value['guard_hashes'],
                               'worktree': candidate_value['worktree'], 'evidence': intent['evidence'],
                               'evidence_snapshot': intent['evidence_snapshot'],
                               'status': 'committed'}
        if intent.get('index_backup'):
            task['publication']['index_backup'] = intent['index_backup']
        if intent['phase'] in ('push_pending', 'verified'):
            if remote_sha(root, frozen) == sha:
                _evidence_unchanged(task)
                intent['phase'] = 'verified'
                _atomic_json(path, intent)
                _close_verified(store, task)
            else:
                task['publication']['status'] = 'push_pending'
        return task['publication']


def _resume_publication(store: Any, task: dict[str, Any]) -> str | None:
    """Complete a recorded publication or return None when a commit is needed."""
    if (closed := _closed_publication(task)) is not None:
        return closed['commit']
    task_id = task['id']
    publication = task.get('publication', {})
    if publication.get('commit') and publication.get('status') != 'verified_local_changes':
        return push(store, task_id)
    if _pending_intent(_journal_path(task['root'], task_id), publication):
        recovered = recover(store, task_id)
        if recovered['status'] == 'verified':
            return recovered['commit']
        return push(store, task_id)
    if publication.get('status') == 'verified_local_changes' and not _owned_local_changes(task):
        return push(store, task_id)
    return None


def _check_publication_base(store: Any, task: dict[str, Any]) -> None:
    """Catch an incompatible outgoing history before adding a local commit.

    The remote query runs outside the shared lock. This is an early diagnostic,
    not a substitute for rechecking every outgoing commit at push time.
    """
    root, frozen = task['root'], task['target']
    _target_current(root, frozen)
    head = _text(root, 'rev-parse', '--verify', 'HEAD')
    old = remote_sha(root, frozen)
    if head == old:
        return
    approved = _approved(store, root)
    for sha in _outgoing(root, head, old or '0' * len(head)):
        if sha not in approved or approved[sha]['target'] != frozen:
            raise GitError(f'Existing commit {sha[:12]} lacks review for this destination. '
                           'No new commit created. Inspect outgoing history and the authorized Git destination')


def publish(store: Any, task_id: str, message: str | None = None) -> str:
    """Publish a ready task or resume its recorded Git transaction.

    Args:
        store: Task ledger shared with the Git hooks.
        task_id: Exact task selected for authorized publication.
        message: Commit message for a new manual publication. A contract message
            supplies it for automatic tasks. Retries retain the recorded SHA.

    Returns:
        The commit SHA verified at the task's frozen destination.

    Raises:
        GitError: The task cannot publish, or a Git publication step failed.
        StateError: New publication needs current checks and independent approval.
    """
    task = store.get(task_id)
    if task.get('mode', 'publish') != 'publish':
        raise GitError('A local task cannot publish')
    if (sha := _resume_publication(store, task)) is not None:
        return sha
    try:
        _check_publication_base(store, task)
    except GitError:
        # A concurrent publisher can advance both HEAD and the remote between
        # the two reads. Only a durable receipt for this task permits recovery.
        if (sha := _resume_publication(store, store.get(task_id))) is not None:
            return sha
        raise
    try:
        commit(store, task_id, message)
    except _RecordedPublication:
        # Another caller recorded progress after this caller read the task.
        if (sha := _resume_publication(store, store.get(task_id))) is not None:
            return sha
        raise
    return push(store, task_id)
