"""Deliver authorized new local files using a read-only Constellation ledger."""

from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
import unicodedata
from uuid import uuid4

from resources.production_io import promote_directory_at

from .git import _run, _text, private_path
from .projects import load_projects
from .state import SOURCE, StateError, Store, require_unowned_paths, validate_paths


def _key(name: str) -> str:
    """Compare paths conservatively across case and Unicode filesystem aliases."""
    return unicodedata.normalize('NFD', name.casefold())


def _ordinary(path: str, policy: dict) -> None:
    """Reject metadata, control files, private paths and ambiguous spellings."""
    name = PurePosixPath(path)
    if (not name.parts or str(name) != path or '\\' in path
            or any(ord(char) < 32 for char in path)
            or any(part.startswith('.') or part.casefold() in {'agents.md', 'claude.md'}
                   for part in name.parts)
            or private_path(path, policy)):
        raise StateError('Local delivery requires ordinary files outside private and control paths')


def _parent_descriptor(handles: ExitStack, root: Path, parts: tuple[str, ...], *, source: bool = False) -> int:
    """Walk real directories, using search-only access for source ancestors."""
    access = getattr(os, 'O_SEARCH', getattr(os, 'O_PATH', os.O_RDONLY)) if source else os.O_RDONLY
    flags = access | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    handles.callback(os.close, fd)
    for part in parts:
        if not source and part not in os.listdir(fd):
            raise StateError('The destination parent must exist with its exact spelling')
        fd = os.open(part, flags, dir_fd=fd)
        handles.callback(os.close, fd)
    return fd


def _copy_entry(source_parent: int, source: Path, target_parent: int, target_name: str,
                destination: str, policy: dict, projects: list[dict]) -> tuple[bool, int]:
    """Copy ordinary bytes or a tree into private staging using open directories."""
    _ordinary(destination, policy)
    name = source.name
    _ordinary(name, {})
    # macOS temporary folders have an OS-owned /private prefix.
    source_name = source.as_posix()
    if sys.platform == 'darwin' and (source.is_relative_to('/private/tmp') or
                                     source.is_relative_to('/private/var/folders')):
        source_name = source.relative_to('/private').as_posix()
    client_paths = ('/'.join(source.parts[index:]) for index, part in enumerate(source.parts)
                    if part.casefold() in {'.codex', '.claude'})
    if (private_path(source_name) or any(private_path(path) for path in client_paths)
            or '.git' in (part.casefold() for part in source.parts)):
        raise StateError('Select a source outside private paths and Git metadata')
    for item in projects:
        owner = Path(item['root'])
        if source.is_relative_to(owner) and private_path(source.relative_to(owner).as_posix(), item):
            raise StateError('The source belongs to a private project path')
    entry = os.stat(name, dir_fd=source_parent, follow_symlinks=False)
    directory = stat.S_ISDIR(entry.st_mode)
    if not directory and (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1):
        raise StateError('The source must contain only ordinary files and directories')
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with ExitStack() as handles:
        src = os.open(name, flags | (os.O_DIRECTORY if directory else 0), dir_fd=source_parent)
        handles.callback(os.close, src)
        opened = os.fstat(src)
        if not os.path.samestat(entry, opened) or entry.st_mode != opened.st_mode:
            raise StateError('A source entry changed while opening it')
        if sys.platform == 'darwin':
            # Verify the kernel's spelling without listing ancestors. Case-insensitive
            # lookup must not turn a differently spelled project path into a public one.
            import fcntl
            actual = fcntl.fcntl(src, fcntl.F_GETPATH, bytes(1024)).split(b'\0', 1)[0]
            if unicodedata.normalize('NFC', os.fsdecode(actual)) != unicodedata.normalize('NFC', str(source)):
                raise StateError('Select the canonical source path with its exact spelling')
        if directory:
            os.mkdir(target_name, 0o700, dir_fd=target_parent)
            dst = os.open(target_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=target_parent)
            handles.callback(os.close, dst)
            names = sorted(os.listdir(src))
            if len({_key(child) for child in names}) != len(names):
                raise StateError('Source names collide under case or Unicode normalization')
            count = 0
            for child in names:
                _, copied = _copy_entry(src, source / child, dst, child, destination + '/' + child,
                                        policy, projects)
                count += copied
        else:
            mode = 0o600 | (entry.st_mode & 0o100)
            dst = os.open(target_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode, dir_fd=target_parent)
            with os.fdopen(dst, 'wb') as output, os.fdopen(src, 'rb', closefd=False) as input_file:
                shutil.copyfileobj(input_file, output)
                output.flush()
                os.fsync(dst)
            count = 1
        if os.fstat(src).st_ctime_ns != opened.st_ctime_ns:
            raise StateError('The source changed while being copied')
        return directory, count


def _require_vacant(root: Path, destination: str, store: Store) -> None:
    """Respect reserved files, versioned deletions, and their filesystem aliases."""
    key = _key(destination)
    tasks = [{**task, 'paths': [_key(path) for path in task['paths']]}
             for task in store.list_tasks() if task['status'] != 'closed' and task['root'] == str(root)]
    require_unowned_paths(root, [key], tasks)
    tracked = _run(root, 'ls-files', '--cached', '-z')
    if _text(root, 'rev-parse', '--verify', '--quiet', 'HEAD', allowed_exit=(0, 1)):
        tracked += _run(root, 'ls-tree', '-r', '-z', '--name-only', 'HEAD')
    for item in tracked.split(b'\0'):
        path = _key(os.fsdecode(item))
        if path == key or path.startswith(key + '/') or key.startswith(path + '/'):
            raise StateError('The destination overlaps a versioned file or staged change')


def deliver_local(store: Store, root: Path, source: Path, destination: str) -> dict[str, str | int]:
    """Deliver a prepared file or directory to one new local name on macOS or Linux.

    Args:
        store: Read-only view of the initialized shared ledger.
        root: Exact primary worktree of a native project or a GitHub workspace repository.
        source: An authorized regular file or directory containing the selected artifacts.
        destination: Literal repository-relative new name under an existing directory.

    Returns:
        The destination and count of regular files after exclusive atomic publication.

    Raises:
        StateError: The owner, reservations, source, destination or platform disallow delivery.
        OSError: The source, destination, or ledger is inaccessible, or publication fails.
    """
    if sys.platform != 'darwin' and not sys.platform.startswith('linux'):
        raise StateError('Local delivery requires macOS or Linux')
    root = root.expanduser().resolve(strict=True)
    projects = load_projects(SOURCE, state_dir=store.root)
    project = next((item for item in projects if Path(item['root']) == root), None)
    in_workspace = any(item['id'] == 'workspace' and root.is_relative_to(item['root']) for item in projects)
    if ((project is None and not in_workspace) or (project and project['management'] != 'native')
            or Path(_text(root, 'rev-parse', '--path-format=absolute', '--git-common-dir')) != root / '.git'
            or (root / '.git').is_symlink()):
        raise StateError('Select the exact primary Git owner in the native registry or GitHub workspace')
    policy = project or {}
    _ordinary(destination, policy)
    path = PurePosixPath(destination)
    if path.is_absolute():
        raise StateError('The destination must be relative to the selected owner')
    source = source.expanduser().absolute()
    if sys.platform == 'darwin' and source.parts[1:2] in {('tmp',), ('var',)}:
        source = Path('/private', *source.parts[1:])
    if source != source.resolve(strict=True):
        raise StateError('The source must not traverse links or parent references')
    if (root / path.parent).is_relative_to(source):
        raise StateError('The source directory contains the destination')

    with store._observe(required=True), ExitStack() as handles:
        validate_paths(root, {destination: 'deliver-local'})
        _require_vacant(root, destination, store)
        parent = _parent_descriptor(handles, root, path.parts[:-1])
        if any(_key(name) == _key(path.name) for name in os.listdir(parent)):
            raise StateError('The delivery destination already exists')
        src_parent = _parent_descriptor(handles, Path(source.anchor), source.parts[1:-1], source=True)
        stage = '.constellation-delivery-' + uuid4().hex
        os.mkdir(stage, 0o700, dir_fd=parent)
        handles.callback(shutil.rmtree, stage, dir_fd=parent)
        staged = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        handles.callback(os.close, staged)
        directory, count = _copy_entry(src_parent, source, staged, 'payload', destination, policy, projects)
        current_parent = _parent_descriptor(handles, root, path.parts[:-1])
        if not os.path.samestat(os.fstat(parent), os.fstat(current_parent)):
            raise StateError('The destination directory moved during delivery')
        validate_paths(root, {destination: 'deliver-local'})
        _require_vacant(root, destination, store)
        if any(_key(name) == _key(path.name) for name in os.listdir(parent)):
            raise StateError('The delivery destination already exists')
        if directory:
            promote_directory_at(staged, 'payload', parent, path.name)
        else:
            os.link('payload', path.name, src_dir_fd=staged, dst_dir_fd=parent, follow_symlinks=False)
    return {'status': 'delivered', 'destination': destination, 'files': count}
