"""Bind private learning capture to the centrally configured OmarOS Git owner."""
from __future__ import annotations

import json
import os
import secrets
import stat
import subprocess
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

PROJECTS = Path(__file__).resolve().parents[1] / "profiles/projects.json"
RECEIPT = Path(".local/state/constellation/vault-identity.json")


class HookError(ValueError):
    """The selected vault cannot be established from the central profile."""


def vault_binding(root: Path) -> dict[str, Any]:
    """Return the identity of a canonical Git owner without inherited Git overrides.

    Args:
        root: Absolute canonical path of the vault, not a nested directory.

    Returns:
        Root path and filesystem identities for the owner and Git directory.

    Raises:
        HookError: A symlink, non-owner directory, or invalid Git root is selected.
    """
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise HookError("The vault must be a canonical absolute directory")
    marker = root / ".git"
    if marker.is_symlink() or not marker.exists():
        raise HookError("The vault must have a real Git owner")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(PATH=os.defpath, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "rev-parse", "--show-toplevel", "--absolute-git-dir"],
                            cwd=root, env=env, capture_output=True, text=True, timeout=5)
    lines = result.stdout.splitlines()
    if result.returncode or len(lines) != 2 or Path(lines[0]) != root:
        raise HookError("The vault must be its own Git owner")
    git_dir = Path(lines[1])
    if git_dir.resolve(strict=True) != git_dir or not git_dir.is_dir():
        raise HookError("The Git directory must be canonical")
    owner, git = root.stat(), git_dir.stat()
    return {"schema": 1, "root": str(root), "owner": [owner.st_dev, owner.st_ino],
            "git_dir": [git.st_dev, git.st_ino]}


def _registration(profile: Path, name: str) -> dict[str, Any]:
    """Require a unique match in the central profile before inspecting the root."""
    if profile.is_symlink() or not stat.S_ISREG(profile.stat().st_mode):
        raise HookError("The central project profile must be a regular file")
    with profile.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise HookError("The project profile is too large")
    projects = json.loads(raw)["projects"]
    candidates = [p for p in projects if p.get("id") == "omaros"]
    if len(candidates) != 1 or candidates[0].get("root") != name:
        raise HookError("Private capture requires the centrally configured OmarOS root")
    return candidates[0]


def _binding_home() -> Path | None:
    """Restrict local enrollment to the installed source and the actual POSIX account."""
    if os.name != "posix":
        return None
    import pwd

    try:
        home = Path(pwd.getpwuid(os.geteuid()).pw_dir)
    except KeyError as error:
        raise HookError("The effective user has no registered home directory") from error
    if home / "GitHub/Constellation/profiles/projects.json" != PROJECTS:
        return None
    if not home.is_absolute() or PROJECTS.resolve(strict=True) != PROJECTS:
        raise HookError("Local enrollment requires a canonical installation path")
    return home


@contextmanager
def _state_directory(home: Path) -> Iterator[int | None]:
    """Pin the existing private directory without creating state or following links."""
    with ExitStack() as handles:
        directory = None
        for part in (str(home), *RECEIPT.parent.parts):
            try:
                directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                    dir_fd=directory)
            except FileNotFoundError:
                yield None
                return
            handles.callback(os.close, directory)
            info = os.fstat(directory)
            if info.st_uid != os.geteuid() or info.st_mode & 0o022:
                raise HookError("Vault identity requires owner-controlled state directories")
            try:
                os.stat(".git", dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise HookError("Vault identity must stay outside Git")
        yield directory


def _read_identity(directory: int) -> bytes | None:
    """Distinguish absent enrollment from a damaged or untrusted receipt."""
    try:
        descriptor = os.open(RECEIPT.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077
                or info.st_uid != os.geteuid() or info.st_dev != os.fstat(directory).st_dev):
            raise HookError("Vault identity must be a private, singly linked local file")
        if info.st_size > 8192:
            raise HookError("The local vault identity is too large")
        return stream.read(8193)


def _create_identity(directory: int, data: bytes) -> None:
    """Publish a complete receipt without replacing a concurrent enrollment."""
    temporary = ".vault-identity-" + secrets.token_hex(12)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(temporary, flags, 0o600, dir_fd=directory)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(descriptor)
        os.link(temporary, RECEIPT.name, src_dir_fd=directory, dst_dir_fd=directory,
                follow_symlinks=False)
    finally:
        os.unlink(temporary, dir_fd=directory)
    os.fsync(directory)


def _identity(project: dict[str, Any], binding: dict[str, Any], directory: int) -> bytes:
    """Match both enrolled inodes to the receipt's current filesystem."""
    # Device numbers can change across mounts. Compare all three objects on
    # this mount, while keeping the catalog's path and both inode requirements.
    root = Path(binding["root"])
    # Legacy installations can have an owner-controlled 0755 directory but no
    # receipt. Require private storage whenever using or creating a receipt.
    state = os.fstat(directory)
    if state.st_mode & 0o077:
        raise HookError("The Constellation state directory must be private")
    device = state.st_dev
    expected = project.get("filesystem_identity", {})
    if project.get("management") != "native" or not isinstance(expected, dict):
        raise HookError("Local enrollment requires a registered native vault")
    for key, path in (("owner", root), ("git_dir", root / ".git")):
        info = path.lstat()
        original = expected.get(key)
        if (not isinstance(original, list) or len(original) != 2
                or not all(type(value) is int for value in original) or original[1] != info.st_ino
                or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o022 or info.st_dev != device
                or binding[key] != [device, info.st_ino]):
            raise HookError("The registered vault filesystem identity changed")
    if expected["owner"][0] != expected["git_dir"][0]:
        raise HookError("Local enrollment requires a single registered vault filesystem")
    record = {"schema": 1, "root": str(root), "owner_inode": binding["owner"][1],
              "git_dir_inode": binding["git_dir"][1]}
    return (json.dumps(record, sort_keys=True) + "\n").encode()


def bind_vault(root: Path, *, apply: bool = False) -> dict[str, Any]:
    """Preview or explicitly pin the registered private vault to local state.

    Args:
        root: Exact canonical root already registered for private capture.
        apply: Create the private receipt exclusively when absent. Existing
            receipts are verified and never replaced.

    Returns:
        The receipt location, observed inode numbers and status (preview,
        created or current). The vault and its Git metadata stay untouched.

    Raises:
        HookError: The registration, account, filesystem or receipt disagrees.
        OSError: State is inaccessible or an exclusive write fails.
    """
    if not isinstance(apply, bool):
        raise HookError("Enrollment requires an explicit boolean apply flag")
    home = _binding_home()
    if home is None:
        raise HookError("Run vault enrollment from the canonical POSIX installation")
    project = _registration(PROJECTS, str(root))
    binding = vault_binding(root)
    with _state_directory(home) as directory:
        if directory is None:
            raise HookError("Initialize the user's private Constellation state before enrollment")
        expected = _identity(project, binding, directory)
        current = _read_identity(directory)
        status = "preview"
        if current is not None:
            if current != expected:
                raise HookError("The local vault identity differs from the registered vault")
            status = "current"
        elif apply:
            _create_identity(directory, expected)
            if _read_identity(directory) != expected:
                raise HookError("The new local vault identity could not be verified")
            status = "created"
    return {"status": status, "path": str(home / RECEIPT), **json.loads(expected)}


def check_profile_binding(profile: Path, name: str) -> dict[str, Any]:
    """Verify an enrolled vault or apply the original strict device-and-inode check.

    Fixture profiles never consult the installed user's state. A bad receipt
    is an error even if the legacy device number happens to match again.
    """
    project = _registration(profile, name)
    binding = vault_binding(Path(name))
    if profile == PROJECTS and (home := _binding_home()) is not None:
        with _state_directory(home) as directory:
            if directory is not None and (record := _read_identity(directory)) is not None:
                if record != _identity(project, binding, directory):
                    raise HookError("The local vault identity differs from the registered vault")
                return binding
    expected = project.get("filesystem_identity")
    if expected != {key: binding[key] for key in ("owner", "git_dir")}:
        raise HookError("The registered vault filesystem identity changed")
    return binding


def check_vault_registration(home: Path, name: str, *, require_bound: bool) -> dict[str, Any]:
    """Validate the central profile; home is retained only for the skill API.

    CODEX_HOME and project-controlled files cannot select another private vault.
    """
    return check_profile_binding(PROJECTS, name)
