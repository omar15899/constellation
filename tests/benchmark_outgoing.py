"""Compare outgoing-history checks on synthetic trees in a disposable Git owner."""

from __future__ import annotations

import argparse
from collections.abc import Callable
import importlib.util
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

Check = Callable[[Path, str, str], list[str]]


def _checker(source: Path, name: str) -> Check:
    """Load a trusted checkout under its own package name for paired timing."""
    spec = importlib.util.spec_from_file_location(name, source / "constellation/__init__.py")
    if not spec or not spec.loader:
        raise ValueError("Expected a trusted Constellation source checkout")
    package = importlib.util.module_from_spec(spec)
    sys.modules[name] = package
    spec.loader.exec_module(package)
    return importlib.import_module(f"{name}.git").check_outgoing


def _history(root: Path, files: int, commits: int, *, dense: bool) -> tuple[str, list[str]]:
    """Build a local object graph. Return the baseline and oldest-first changes."""
    def git(*args: str, data: str = "") -> str:
        return subprocess.check_output(["git", "-C", str(root), *args], input=data, text=True).strip()

    git("init", "--quiet", "-b", "main")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "user.name", "Local fixture")
    paths = [f"src/group{i // 100:03}/module{i:05}.py" for i in range(files)]

    def update(selected: list[str], content: str) -> None:
        blob = git("hash-object", "-w", "--stdin", data=content)
        entries = "".join(f"100644 {blob}\t{name}\n" for name in selected)
        git("update-index", "--add", "--index-info", data=entries)

    update(paths, "fixture\n")
    head = baseline = git("commit-tree", git("write-tree"), "-m", "Baseline")
    changes = []
    for index in range(commits):
        update(paths if dense else [paths[index]], f"value={index}\n")
        head = git("commit-tree", git("write-tree"), "-p", head, "-m", "Modify fixture")
        changes.append(head)
    return baseline, changes


def _measure(root: Path, baseline: str, changes: list[str], checks: dict[str, Check]) -> dict:
    """Alternate order, discard the warm-up pair and verify every returned SHA."""
    samples: dict[str, list[float]] = {name: [] for name in checks}
    order = list(checks)
    for repetition in range(8):
        for name in order:
            start = time.perf_counter()
            result = checks[name](root, changes[-1], baseline)
            elapsed = time.perf_counter() - start
            if result != changes[::-1]:
                raise AssertionError(f"{name} returned an unexpected history")
            if repetition:
                samples[name].append(round(elapsed * 1000, 2))
        order.reverse()
    return {name: {"median_ms": statistics.median(times), "ms": times} for name, times in samples.items()}


def main() -> None:
    """Compare a trusted local baseline with this checkout, without any remote."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="Trusted source directory. Its Git module runs locally.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        home = Path(temporary).resolve()
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(HOME=str(home), XDG_CONFIG_HOME=str(home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        with patch.dict(os.environ, env, clear=True):
            checks = {"before": _checker(args.baseline.resolve(), "baseline"),
                      "after": _checker(Path(__file__).resolve().parents[1], "candidate")}
            for name, files, commits, dense in (("small", 100, 4, False), ("sparse", 12000, 16, False),
                                                ("dense", 12000, 4, True)):
                root = home / name
                root.mkdir()
                baseline, changes = _history(root, files, commits, dense=dense)
                print(json.dumps({name: _measure(root, baseline, changes, checks)}), flush=True)


if __name__ == "__main__":
    main()
