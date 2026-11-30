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
from typing import Any, Mapping, TextIO

from .platform_support import IS_WINDOWS
from .state import EngieLearningStore, Store


COORDINATOR_REVIEW_GUIDANCE = (
    "If you are coordinating a substantive change, use the client's native delegation tool. "
    "Honor the user's scope and any request to work alone. Handle trivial edits and routine "
    "questions directly. Assign independent implementation work when useful, giving each "
    "author exclusive files. After integration and permitted checks, dispatch an independent "
    "read-only reviewer to inspect the actual candidate against the request. Supply the "
    "scope, version, checks and evidence limits. Add a specialist when a distinct risk warrants "
    "it. On follow-up turns, integrate returned findings and reuse any pending review or "
    "approval for the same candidate and scope. Wait for results, correct defects and obtain "
    "review of the revised candidate. Have a verifier independent of the "
    "authors and finder assess each finding's resolution. If delegation is unavailable, report "
    "the review that remains outstanding. A delegated agent returns its work to the coordinator."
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


def destructive_command_reason(command: str) -> str | None:
    """Retain Omar's existing direct-command deny rules across shell aliases.

    This detects common direct forms, not all equivalent programs. The native
    client's own permissions and exact Git gates remain independent boundaries.
    """
    direct = (r"(?:^|[;&|\n])\s*(?:(?:sudo|command)\s+)*"
              r"(?:env(?:\s+[A-Za-z_][A-Za-z0-9_]*=\S+)*\s+)?"
              r"(?:[^\s]*?/)?(?:rm|rmdir|curl|wget)(?:\s|$)")
    if re.search(direct, command, re.IGNORECASE):
        return "Direct rm/rmdir/curl/wget is forbidden; use a recoverable operation or reviewed network tool."
    if IS_WINDOWS:
        windows_direct = (
            r"(?:^|[;&|\n])\s*(?:&\s+)?"
            r"(?:Microsoft\.PowerShell\.(?:Management|Utility)\\)?"
            r"(?:Remove-Item|del|erase|rd|ri|rmdir|Invoke-WebRequest|Invoke-RestMethod|"
            r"iwr|irm|curl(?:\.exe)?|wget(?:\.exe)?)(?:\s|$)"
        )
        if re.search(windows_direct, command, re.IGNORECASE):
            return "Use a recoverable operation or reviewed network tool for this Windows command."
    git_prefix = r"\bgit(?:\.exe)?(?:\s+-C\s+(?:'[^']*'|\"[^\"]*\"|\S+))?\s+"
    rules = (
        (r"reset\s+[^\n;&|]*--hard\b", "Hard reset discards local work."),
        (r"push\b[^\n;&|]*(?:--force(?:-with-lease)?|-f)(?:\s|$)", "Force push rewrites remote history."),
        (r"clean(?:\s|$)", "Git clean removes untracked work."),
        (r"filter-branch(?:\s|$)", "Filter-branch rewrites history."),
        (r"checkout\s+--(?:\s|$)", "Checkout can discard local edits."),
    )
    for pattern, reason in rules:
        if re.search(git_prefix + pattern, command, re.IGNORECASE):
            return reason
    return None


def _identity(payload: Mapping[str, Any]) -> tuple[str, str]:
    session = payload.get("session_id")
    actor = payload.get("agent_id") or session
    if not isinstance(session, str) or not session or not isinstance(actor, str) or not actor:
        raise HookError("A task reminder requires native session and agent identity")
    return session, actor


def _participates(task: Mapping[str, Any], session: str, actor: str | None) -> bool:
    # A native child may get its own session ID. Its declared author ID still
    # associates it with this task; this does not authenticate identities.
    return (task.get("session_id", task.get("coordinator")) == session
            or actor == task.get("coordinator")
            or actor in task.get("assignments", {}).values())


def _actor(task: Mapping[str, Any], session: str, observed: str) -> str | None:
    """Resolve task-local native routing UUIDs to their declared agent labels.

    Codex may return a canonical agent label when spawning but use a session
    UUID in hook events. For a subagent, the native event carries the owning
    parent session_id separately from the child's agent_id. This association is
    runtime routing evidence, not identity authentication. Old records without
    a mapping keep their behavior when selecting pending tasks.
    """
    mapping = task.get("actor_sessions", {})
    if (not isinstance(mapping, dict)
            or any(not isinstance(name, str) or not isinstance(value, str)
                   or not name or not value for name, value in mapping.items())
            or len(set(mapping.values())) != len(mapping)):
        raise HookError("Task has an ambiguous actor-to-session association")
    parent_session = task.get("session_id", task.get("coordinator"))
    if observed in mapping:
        return observed if session in {mapping[observed], parent_session} else None
    for name, value in mapping.items():
        if value == observed:
            return name if session in {value, parent_session} else None
    return observed


def _active(store: Store | None) -> list[dict[str, Any]]:
    """Read both applicable ledgers through their atomic, nonmutating views."""
    # Publication holds the ledger lock while talking to Git. Native hooks must
    # use atomic record snapshots: waiting for that lock can exceed the native
    # hook timeout and interrupt a task reminder.
    if store is not None:
        tasks = store.list_tasks()
    else:
        tasks = Store(read_only=True).list_tasks()
        private = EngieLearningStore.existing()
        if private is not None:
            tasks += private.list_tasks()
    return [task for task in tasks if task.get("status") != "closed"]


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
    """Report pending work once, retaining all state for later recovery.

    A continuation cannot claim completion or loop indefinitely: when the client
    sends stop_hook_active=true, return an advisory and leave the task open.
    """
    try:
        session, actor = _identity(payload)
        tasks = [task for task in _active(store)
                 if _participates(task, session, _actor(task, session, actor))]
        if not tasks:
            return {}
        ids = ", ".join(str(task["id"]) for task in tasks[:8])
        reason = (f"Constellation has pending local tasks: {ids}. Inspect status, record evidence, "
                  "and finish or report the remaining obligations. A successful push needs the exact remote SHA.")
        if payload.get("stop_hook_active") is True:
            return {"systemMessage": reason + " Tasks remain open; this continuation is not blocked again."}
        return {"decision": "block", "reason": reason}
    except (ValueError, OSError, KeyError, TypeError):
        reason = "Constellation cannot inspect local pending work; no task completion is certified."
        return ({"systemMessage": reason} if payload.get("stop_hook_active") is True
                else {"decision": "block", "reason": reason})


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
        directory = str(Path(state_dir).expanduser().resolve())
        ledger_command = _shell_command([*arguments, '--state-dir', directory])
        prefix += ("For shared-ledger commands (pull, save-note, deliver-local and the task lifecycle), "
                   f"use this exact prefix: {ledger_command}\n")
    return prefix + (
        "For requested changes to OmarOS or repositories in Omar's GitHub workspace, "
        "identify each exact Git owner from the request and follow its local instructions. "
        "Edit requested files directly wherever the native client and operating system allow. "
        "Local edits require no Constellation task, registration or path assignment. "
        "Use save-note and deliver-local when their local delivery receipts are useful. "
        "Before new online work, run pull ROOT for each affected owner. If skipped, retain "
        "local work and continue compatible changes. A change request in Omar's own repository "
        "authorizes committing and pushing the requested, reviewed files to its established "
        "remote and branch. Resolve any unknown owner or destination before publication. Use "
        "a publish contract with exact paths, destination and publication_message. Complete "
        "its checks and independent review to commit, push and verify the remote SHA. Other "
        "owners require their own publication authorization. Keep private and local-only work "
        "local. Respect offline requests and read-only consultations."
    )


def _prompt_guidance(payload: Mapping[str, Any], *, include_git: bool) -> dict[str, Any]:
    """Supply review instructions when a user submits a request to the coordinator.

    Args:
        payload: Native event envelope. Only the child identity is consulted.
        include_git: Retain the repository workflow in Codex's prompt hook.

    Returns:
        Context for the native client, or an empty object for a child without
        other guidance. The coordinator interprets the request and uses its own
        tools and conversation state to dispatch and await each reviewer.
    """
    context = []
    if include_git:
        context.append(_git_workflow_guidance())
    if not payload.get('agent_id'):
        context.append(COORDINATOR_REVIEW_GUIDANCE)
    if not context:
        return {}
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                   "additionalContext": "\n\n".join(context)}}


def main(event: str, stdin: TextIO | None = None) -> int:
    """Read one native hook object and emit one decision without storing input."""
    if event not in {"pre-tool", "stop", "prompt-submit", "review-prompt"}:
        raise ValueError("Unsupported hook event")
    try:
        payload = json.load(stdin or sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("Hook input must be an object")
    except (ValueError, OSError):
        output = (_deny("Malformed hook payload") if event == "pre-tool" else
                  {"systemMessage": "Constellation received a malformed hook payload."})
    else:
        if event in {"prompt-submit", "review-prompt"}:
            output = _prompt_guidance(payload, include_git=event == "prompt-submit")
        elif event == "pre-tool":
            output = pre_tool(payload)
        else:
            output = stop(payload)
    print(json.dumps(output))
    # JSON decisions need successful hook transport; exit 2 is reserved by
    # clients for hook errors and can hide the structured denial.
    return 0
