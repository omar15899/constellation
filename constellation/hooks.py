"""Native hooks for prompt guidance, shell command checks and unfinished work.

Local edits use the native client permissions. Git publication checks operate
on the exact candidate independently of these hooks.
Hook payloads and command output are never stored by this module.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shlex
import sys
from typing import Any, Iterator, Mapping, TextIO

from .platform_support import IS_WINDOWS
from .state import Store


COORDINATOR_REVIEW_GUIDANCE = (
    "Coordinator: automatically commission independent review for behavior changes, "
    "including a single-file fix, and other substantive work. Honor requests to work "
    "alone. Handle routine questions and cosmetic edits directly. Assign independent "
    "implementation work when useful, with exclusive files per author. A read-only "
    "reviewer can examine a single author's change. For tracked publication declare "
    "all required native IDs in required_reviewers when opening the task. After "
    "integration and permitted checks, use the native delegation tool to dispatch "
    "ecosystem_reviewer before commit, push or delivery. Give the reviewer the actual "
    "candidate, request, version, scope and evidence limits. Add a specialist for "
    "distinct risks. Await all reports. Have a verifier independent of the finder "
    "and authors check material fixes. Refresh review after changes. If delegation "
    "is unavailable, report the outstanding review. Workers return to the coordinator."
)

POST_EDIT_GUIDANCE = (
    "Coordinator: for behavior changes, even in one file, and other substantive edits, "
    "group related patches and dispatch a read-only ecosystem_reviewer before commit, push "
    "or delivery. Supply the exact candidate and permitted check results. Add "
    "ecosystem_security_reviewer for permission, privacy or publication risks. Await all reports. "
    "Reuse reviews only for unchanged scope and version. Honor requests to work alone."
)


class HookError(ValueError):
    """A native hook field or patch declaration is malformed."""


def _deny(reason: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
            "permissionDecision": "deny", "permissionDecisionReason":
            f"Constellation: {reason}"}}


def _tool(payload: Mapping[str, Any]) -> str:
    name = payload.get("tool_name", "")
    if not isinstance(name, str):
        raise HookError("Tool name is malformed")
    return re.split(r"[./]|__", name)[-1].casefold()


def patch_paths(patch: str) -> list[str]:
    """Extract all patch targets, including both endpoints of every move.

    Args:
        patch: A native apply_patch envelope, never shell source.

    Returns:
        Exact path strings in the patch. Content lines are not interpreted.

    Raises:
        HookError: The envelope or a path declaration is ambiguous.
    """
    lines = patch.strip().splitlines()
    if (len(lines) < 3 or lines[0] != "*** Begin Patch"
            or lines[-1] != "*** End Patch" or "\x00" in patch):
        raise HookError("Unsupported patch envelope")
    paths: list[str] = []
    move_allowed = False
    for line in lines[1:-1]:
        match = re.fullmatch(r"\*\*\* (Add File|Update File|Delete File|Move to): (.+)", line)
        if match:
            operation, name = match.groups()
            if operation == "Move to" and not move_allowed:
                raise HookError("Move has no preceding update")
            if name.strip() != name or any(ord(char) < 32 for char in name):
                raise HookError("Ambiguous edit path")
            paths.append(name)
            move_allowed = operation == "Update File"
        elif line.startswith("*** ") and line != "*** End of File":
            raise HookError("Unknown patch directive")
        elif line:
            move_allowed = False
    if not paths:
        raise HookError("Patch contains no file operations")
    return paths


def _direct_commands(command: str) -> Iterator[list[str]]:
    """Separate direct shell invocations while keeping quoted arguments together.

    This is a compatibility check for common commands. It never evaluates the
    input or attempts to reconstruct expansions, scripts or nested shells.
    """
    separators = ";&|\n"
    lexer = shlex.shlex(command, posix=True, punctuation_chars=separators)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    if IS_WINDOWS:
        lexer.escape = ""
    words: list[str] = []
    try:
        for token in lexer:
            if token and not token.strip(separators):
                if words:
                    yield words
                    words = []
            else:
                words.append(token)
    except ValueError:
        # An incomplete quotation leaves no complete command to classify.
        return
    if words:
        yield words


def destructive_command_reason(command: str) -> str | None:
    """Recognize destructive flags on direct commands in the legacy pre-tool hook.

    A branch suffix such as `topic-f` and a quoted commit message describing
    `git push --force` are ordinary data. Native client permissions and project
    validators apply independently.
    """
    for words in _direct_commands(command):
        index = 0
        while index < len(words):
            word = words[index].casefold()
            if word == "sudo" and words[index + 1:index + 2] == ["-u"]:
                index += 3
            elif word in {"sudo", "command", "env"} or re.match(r"^[a-z_][a-z0-9_]*=", word):
                index += 1
            else:
                break
        if index >= len(words):
            continue
        executable = re.split(r"[/\\]", words[index])[-1].casefold()
        if executable in {"rm", "rmdir", "curl", "wget"}:
            return "Use a recoverable operation or reviewed network tool instead of direct rm/rmdir/curl/wget."
        if IS_WINDOWS and executable in {
                "remove-item", "del", "erase", "rd", "ri", "invoke-webrequest", "invoke-restmethod",
                "iwr", "irm", "curl.exe", "wget.exe"}:
            return "Use a recoverable operation or reviewed network tool for this Windows command."
        if executable not in {"git", "git.exe"}:
            continue
        index += 1
        while index < len(words) and words[index] in {"-C", "-c"}:
            index += 2
        if index >= len(words):
            continue
        action, args = words[index].casefold(), words[index + 1:]
        if action in {"reset", "push"}:
            for arg in args:
                if arg in {"--", "#"}:
                    break
                if action == "reset" and arg == "--hard":
                    return "Hard reset discards local work."
                if action == "push" and (arg in {"--force", "--force-with-lease", "-f"}
                                         or arg.startswith("--force-with-lease=")):
                    return "Force push rewrites remote history."
        if action == "clean":
            return "Git clean removes untracked work."
        if action == "filter-branch":
            return "Filter-branch rewrites history."
        if action == "checkout" and args[:1] == ["--"]:
            return "Checkout can discard local edits."
    return None


def _identity(payload: Mapping[str, Any]) -> tuple[str, str]:
    session = payload.get("session_id")
    actor = payload.get("agent_id")
    if actor is None:
        actor = session
    if not isinstance(session, str) or not session.strip() or not isinstance(actor, str) or not actor.strip():
        raise HookError("A task reminder requires native session and agent identity")
    return session, actor


def _participates(task: Mapping[str, Any], session: str, observed: str) -> bool:
    """Match a parent, assigned worker or current session alias for this task.

    Codex may return a canonical agent label when spawning but use a session
    UUID in hook events. For a subagent, the native event carries the owning
    parent session_id separately from the child's agent_id. This association is
    runtime routing evidence. A reused worker name alone must never associate
    an unrelated session with this task.
    """
    mapping = task.get("actor_sessions", {})
    if (not isinstance(mapping, dict)
            or any(not isinstance(name, str) or not isinstance(value, str)
                   or not name or not value for name, value in mapping.items())
            or len(set(mapping.values())) != len(mapping)):
        raise HookError("Task has an ambiguous actor-to-session association")
    parent_session = task.get("session_id", task.get("coordinator"))
    if session == parent_session and observed == session:
        return True
    assignments = task.get("assignments", {})
    if not isinstance(assignments, dict):
        raise HookError("Invalid task assignments")
    actor = next((name for name, alias in mapping.items() if observed == alias), observed)
    if session not in {parent_session, mapping.get(actor, actor)}:
        return False
    return actor == task.get("coordinator") or actor in assignments.values()


def pending_task_ids(payload: Mapping[str, Any], store: Store | None = None) -> list[str]:
    """Return up to eight pending IDs for this session in the shared ledger.

    Private capture has a separate, explicit lifecycle. A global client hook
    never opens that ledger, even for a session working in its repository.

    Args:
        payload: Native routing fields, normalized to session_id and agent_id.
        store: Optional shared ledger, opened read-only by default.

    Returns:
        IDs of open tasks associated with this parent session or worker.

    Raises:
        HookError: Actor or session routing is invalid.
        ValueError: The shared ledger cannot be decoded.
        OSError: Reading a task snapshot failed.
    """
    session, actor = _identity(payload)
    # Publication holds the ledger lock while talking to Git. Native hooks must
    # use atomic record snapshots: waiting for that lock can exceed the native
    # hook timeout and interrupt a task reminder.
    ledger = store if store is not None else Store(read_only=True)
    ids = []
    for task in ledger.list_tasks():
        if task.get("status") != "closed" and _participates(task, session, actor):
            ids.append(task["id"])
            if len(ids) == 8:
                break
    return ids


def pre_tool(payload: Mapping[str, Any], store: Store | None = None) -> dict[str, Any]:
    """Check shell commands and defer file editing to native client permissions.

    The optional store parameter is retained for callers of the hook API.
    Local edits require no ledger access, even when a task is already open.
    """
    try:
        tool = _tool(payload)
    except HookError as error:
        return _deny(str(error))
    if tool not in {"bash", "exec_command", "powershell", "shell", "shell_command"}:
        return {}
    inputs = payload.get("tool_input")
    command = inputs.get("command", inputs.get("cmd", "")) if isinstance(inputs, dict) else ""
    reason = destructive_command_reason(command) if isinstance(command, str) else None
    return _deny(reason) if reason else {}


def stop(payload: Mapping[str, Any], store: Store | None = None) -> dict[str, Any]:
    """Advise on open work without continuing the turn or certifying completion."""
    try:
        ids = pending_task_ids(payload, store)
        if not ids:
            return {}
        return {"systemMessage": f"Constellation tasks remain open. Check status for {', '.join(ids)}."}
    except (ValueError, OSError, KeyError, TypeError, RuntimeError):
        return {"systemMessage": "Constellation could not inspect pending tasks. Their status is unverified."}


def _shell_command(arguments: list[str]) -> str:
    """Quote executable and arguments for PowerShell on Windows or a POSIX shell."""
    if IS_WINDOWS:
        return '& ' + ' '.join("'" + item.replace("'", "''") + "'" for item in arguments)
    return shlex.join(arguments)


def _git_workflow_guidance() -> str:
    """Build Codex's existing Git guidance using the hook's interpreter and ledger."""
    arguments = [str(Path(sys.executable).absolute()), '-I', '-B',
                 str(Path(__file__).resolve().parents[1] / 'constellation.py')]
    prefix = f"For all Constellation commands use this command prefix: {_shell_command(arguments)}\n"
    state_dir = os.environ.get('CONSTELLATION_STATE_DIR')
    if state_dir:
        # The installer can select a ledger just for the hook process. The
        # agent's shell must address that same ledger even from another cwd.
        directory = str(Path(state_dir).expanduser().absolute())
        ledger_command = _shell_command([*arguments, '--state-dir', directory])
        prefix += ("For shared-ledger commands (pull, save-note, deliver-local and the task lifecycle), "
                   f"use this exact prefix: {ledger_command}\n")
    return prefix + (
        "For requested changes to OmarOS or repositories in Omar's GitHub workspace, "
        "identify each exact Git owner from the request and follow its local instructions. "
        "Edit requested files directly wherever the native client and operating system allow. "
        "Local edits require no Constellation task, registration or path assignment. "
        "Use save-note and deliver-local when their local delivery receipts are useful. "
        "Respect offline, local-only and read-only requests. Before new online changes run "
        "pull ROOT once per affected owner. If skipped or unavailable, preserve local work, "
        "report the reason and continue compatible work. A change request in Omar's own "
        "repository authorizes committing and pushing the requested, reviewed files to its "
        "established remote and branch. Use git commit and git push directly. Stage exact paths "
        "only, preserve unrelated staging, check all outgoing commits and verify the exact "
        "remote SHA after pushing. Native Git requires no Constellation task, ledger or hook. "
        "Respect project validators and follow the tracked workflow only when selected. "
        "Other owners need separate publication authority. A repository's visibility or a "
        "directory name alone does not classify its contents. Keep private deliveries local "
        "unless explicitly authorized for the exact data and destination."
    )


def _guidance(event: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Give coordination context to the main thread at prompt and edit events.

    Args:
        event: Adapter action for UserPromptSubmit or PostToolUse.
        payload: Native envelope. Only routing fields and the tool name are used.

    Returns:
        Context for the coordinator, or an empty object for a worker or an
        unrelated tool. The client coordinates review across related edits.
    """
    if any(payload.get(field) for field in ("agent_id", "agent_type", "parent_agent_id")):
        return {}
    if event == "post-edit":
        if payload.get("tool_name") not in ("apply_patch", "functions.apply_patch"):
            return {}
        return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                       "additionalContext": POST_EDIT_GUIDANCE}}
    context = COORDINATOR_REVIEW_GUIDANCE
    if event == "prompt-submit":
        context = _git_workflow_guidance() + "\n\n" + context
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                   "additionalContext": context}}


def main(event: str, stdin: TextIO | None = None) -> int:
    """Read one native hook object and emit one decision without storing input."""
    if event not in {"pre-tool", "stop", "prompt-submit", "review-prompt", "post-edit"}:
        raise ValueError("Unsupported hook event")
    try:
        payload = json.load(stdin or sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("Hook input must be an object")
    except (ValueError, OSError):
        output = (_deny("Malformed hook payload") if event == "pre-tool" else
                  {"systemMessage": "Constellation received a malformed hook payload."})
    else:
        if event in {"prompt-submit", "review-prompt", "post-edit"}:
            output = _guidance(event, payload)
        elif event == "pre-tool":
            output = pre_tool(payload)
        else:
            output = stop(payload)
    print(json.dumps(output))
    # JSON decisions need successful hook transport; exit 2 is reserved by
    # clients for hook errors and can hide the structured denial.
    return 0
