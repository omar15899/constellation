"""Probe a fresh native Codex process without saving prompts or transcripts."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import select
import shlex
import subprocess
import time
import tomllib
from typing import Any


class NativeClient:
    """A short-lived stdio client that issues only read-only metadata requests."""

    def __init__(self, executable: str) -> None:
        self.process = subprocess.Popen([executable, 'app-server', '--stdio'], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if self.process.stdin is None or self.process.stdout is None:
            self.close()
            raise RuntimeError('Native app-server pipes are unavailable')
        self.requests = self.process.stdin
        self.responses = self.process.stdout
        self.buffer = b''
        self.sequence = 0
        try:
            self.call('initialize', {'clientInfo': {'name': 'constellation_native_probe', 'version': '1'},
                                     'capabilities': {'experimentalApi': True}})
            self.requests.write(b'{"method":"initialized"}\n')
            self.requests.flush()
        except BaseException:
            self.close()
            raise

    def call(self, method: str, params: dict[str, Any]) -> Any:
        """Return one matching response, ignoring notifications, within 45 seconds."""
        self.sequence += 1
        request_id = self.sequence
        self.requests.write((json.dumps({'id': request_id, 'method': method, 'params': params}) + '\n').encode())
        self.requests.flush()
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            while b'\n' in self.buffer:
                line, self.buffer = self.buffer.split(b'\n', 1)
                response = json.loads(line)
                if response.get('id') == request_id:
                    if 'error' in response:
                        raise RuntimeError(f'Native {method} failed: {response["error"].get("code")}')
                    return response['result']
            if select.select([self.responses], [], [], 1)[0]:
                chunk = os.read(self.responses.fileno(), 65536)
                if not chunk:
                    raise RuntimeError('Native app-server closed unexpectedly')
                self.buffer += chunk
        raise TimeoutError(f'Native {method} timed out')

    def close(self) -> None:
        """End only the isolated process created by this probe."""
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def _user_hooks_match(source: Path, hooks: list[dict[str, Any]]) -> bool:
    """Check each user event against its direct command and native matcher."""
    expected = {
        'userPromptSubmit': ('prompt-submit', None),
        'postToolUse': ('post-edit', '^apply_patch$'),
        'stop': ('stop', None),
    }
    if len(hooks) != len(expected) or {row['eventName'] for row in hooks} != expected.keys():
        return False
    prefixes = set()
    for row in hooks:
        action, matcher = expected[row['eventName']]
        if (row.get('source') != 'user' or row.get('handlerType') != 'command'
                or row.get('matcher') != matcher):
            return False
        try:
            argv = shlex.split(row['command'])
        except ValueError:
            return False
        if (argv[1:4] != ['-I', '-B', str(source / 'constellation.py')]
                or not Path(argv[0]).is_absolute() or not Path(argv[0]).name.lower().startswith('python')
                or argv[-2:] != ['hook', action]):
            return False
        if len(argv) != 6 and not (len(argv) == 8 and argv[4] == '--state-dir' and Path(argv[5]).is_absolute()):
            return False
        prefixes.add(tuple(argv[:-2]))
    return len(prefixes) == 1


def probe(source: Path, cwds: list[Path], executable: str, require_trust: bool, *,
          user_only: bool = False) -> dict[str, Any]:
    """Inspect discovery and rendered role context, retaining only bounded metadata."""
    source = source.resolve()
    roles = [tomllib.loads(path.read_text())['name'] for path in sorted((source / 'agents').glob('*.toml'))]
    core = {(path.parent.name, path) for path in (source / 'skills/core').glob('*/SKILL.md')}
    client = NativeClient(executable)
    try:
        skills = client.call('skills/list', {'cwds': [str(p) for p in cwds], 'forceReload': True})
        hooks = client.call('hooks/list', {'cwds': [str(p) for p in cwds]})
    finally:
        client.close()
    report: dict[str, Any] = {'fresh_process': True, 'version': subprocess.check_output([executable, '--version'], text=True).strip(), 'contexts': [], 'ok': True}
    for cwd in cwds:
        context_skills = next(item for item in skills['data'] if item['cwd'] == str(cwd))
        context_hooks = next(item for item in hooks['data'] if item['cwd'] == str(cwd))
        selected_skills = [row for row in context_skills['skills'] if Path(row['path']).resolve().is_relative_to(source)]
        selected_hooks = [row for row in context_hooks['hooks']
                          if str(source / 'constellation.py') in (row.get('command') or '')]
        if user_only:
            selected_skills = [row for row in selected_skills if row.get('scope') == 'user']
            observed = {(row['name'], Path(row['path']).resolve()) for row in selected_skills}
            skills_ok = (len(selected_skills) == len(core) == 5 and observed == core
                         and all(row['enabled'] for row in selected_skills))
            hooks_ok = _user_hooks_match(source, selected_hooks)
        else:
            skills_ok = bool(selected_skills)
            hooks_ok = sorted(row['eventName'] for row in selected_hooks) == [
                'preToolUse', 'stop', 'userPromptSubmit']
        # Rendering prompt input is native configuration evidence, not a model
        # response. Keep raw output only in process memory; never publish it.
        prompt = subprocess.run([executable, 'debug', 'prompt-input', 'Inspect installed capabilities only.'], cwd=cwd, capture_output=True, text=True, timeout=60)
        present = {role: role in prompt.stdout for role in roles}
        context = {'cwd': str(cwd), 'roles_present': present, 'skills': [{'name': row['name'], 'path': str(Path(row['path']).resolve()), 'enabled': row['enabled']} for row in selected_skills], 'hooks': [{'event': row['eventName'], 'enabled': row['enabled'], 'trust': row['trustStatus'], 'hash': row['currentHash']} for row in selected_hooks], 'errors': context_skills['errors'] + context_hooks['errors'], 'prompt_render_exit': prompt.returncode}
        context['ok'] = (prompt.returncode == 0 and len(roles) == 8 and all(present.values())
                         and skills_ok and hooks_ok
                         and not context['errors'] and all(row['enabled'] for row in selected_hooks))
        if require_trust:
            context['ok'] = context['ok'] and all(row['trustStatus'] == 'trusted' for row in selected_hooks)
        report['contexts'].append(context)
        report['ok'] = report['ok'] and context['ok']
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--cwd', action='append', type=Path, required=True)
    parser.add_argument('--codex', default='codex')
    parser.add_argument('--require-trust', action='store_true')
    parser.add_argument('--user-only', action='store_true', help='Verify the Codex user-only coordination profile')
    options = parser.parse_args()
    result = probe(options.source, options.cwd, options.codex, options.require_trust, user_only=options.user_only)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
