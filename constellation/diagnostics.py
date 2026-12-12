"""Read-only diagnostics for a single Git owner and optional literal paths."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
from typing import Any, Sequence

from . import git
from .state import SOURCE, owner_profile, validate_paths


def _hook(root: Path, name: str) -> str:
    """Identify the conventional hook Git resolves, without running it."""
    path = Path(git._text(root, 'rev-parse', '--path-format=absolute', '--git-path', f'hooks/{name}'))
    if not path.is_file() or not os.access(path, os.X_OK):
        return 'absent_or_inactive'
    return 'legacy_constellation' if path.resolve() == git.LEGACY_HOOKS / name else 'project_or_user'


def _tracking(root: Path, branch: str) -> dict[str, Any]:
    """Report local tracking information only. Remote URLs stay out of the report."""
    if not branch:
        return {'state': 'detached'}
    try:
        upstream = git._upstream(root, branch)
    except git.GitError:
        return {'state': 'ambiguous_or_local'}
    if not upstream:
        return {'state': 'unconfigured'}
    remote, ref = upstream
    result: dict[str, Any] = {'remote': remote, 'ref': ref, 'state': 'no_tracking_commit'}
    try:
        tracking = git._text(root, 'rev-parse', '--verify', '--quiet', '@{upstream}^{commit}', allowed_exit=(0, 1))
        head = git._text(root, 'rev-parse', '--verify', '--quiet', 'HEAD^{commit}', allowed_exit=(0, 1))
    except git.GitError:
        return {'state': 'unresolved'}
    if tracking and head:
        counts = git._text(root, 'rev-list', '--left-right', '--count', f'{head}...{tracking}').split()
        result.update(state='local_snapshot', ahead=int(counts[0]), behind=int(counts[1]))
    return result


def _paths(root: Path, names: Sequence[str], policy: dict[str, Any]) -> list[dict[str, Any]]:
    """Inspect the index and ignore rules without opening the requested files."""
    results = []
    for name in names:
        validate_paths(root, {name: 'diagnostic'})
        tracked = bool(git._run(root, 'ls-files', '--cached', '-z', '--', name))
        ignored = bool(git._run(root, 'check-ignore', '--no-index', '-z', '--stdin',
                                data=os.fsencode(name) + b'\0', allowed_exit=(0, 1)))
        results.append({'path': name, 'tracked': tracked, 'matches_ignore_rule': ignored,
                        'ignored_by_git': ignored and not tracked,
                        'tracked_publication_restriction': git.private_reason(name, policy)})
    return results


def diagnose(root: Path, paths: Sequence[str] = ()) -> dict[str, Any]:
    """Distinguish native Git, tracked policy and private capture without mutation.

    Args:
        root: Exact checkout root. A child repository must be inspected separately.
        paths: Literal owner-relative file names, echoed only in this local report.

    Returns:
        Local observations. Neither a writable client sandbox nor permission to
        publish at GitHub can be established by these checks.

    Raises:
        GitError: Git cannot resolve the selected owner or metadata.
        StateError: An input path leaves the owner or is ambiguous.
    """
    root = root.expanduser().resolve(strict=True)
    if Path(git._text(root, 'rev-parse', '--show-toplevel')).resolve() != root:
        raise git.GitError('Run doctor on the exact Git owner')
    branch = git._text(root, 'symbolic-ref', '--quiet', 'HEAD', allowed_exit=(0, 1)).removeprefix('refs/heads/')
    directory = git._git_dir(root)
    common = Path(git._text(root, 'rev-parse', '--path-format=absolute', '--git-common-dir'))
    result: dict[str, Any] = {
        'root': str(root), 'branch': branch or None, 'upstream': _tracking(root, branch),
        'index_locked': (directory / 'index.lock').exists(),
        # An access check reflects this process only. It never attempts a write.
        'write_access_hint': {'worktree': os.access(root, os.W_OK),
                              'git_dir': os.access(directory, os.W_OK),
                              'common_git_dir': os.access(common, os.W_OK)},
        'hook_files': {event: _hook(root, event) for event in ('pre-commit', 'pre-push')},
        'remote_access': 'not_checked',
    }
    if paths:
        profile = owner_profile(root) or {}
        result['paths'] = _paths(root, paths, {'private_patterns': profile.get('private_patterns', [])})
    # The capture identity is independent of Git access. Never read its ledger.
    from .state import _engie_project

    project = _engie_project()
    if project and root == Path(project['root']):
        from resources.vault import check_profile_binding

        try:
            check_profile_binding(SOURCE / 'profiles/projects.json', str(root))
        except (ValueError, OSError, subprocess.SubprocessError):
            result['private_capture'] = 'unverified_owner'
        else:
            result['private_capture'] = 'owner_verified'
    return result
