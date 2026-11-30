"""Translate Copilot CLI events into shell checks and task reminders.

The native client runs agents and owns permissions. This adapter neither launches
agents nor runs tests. It never reads transcripts or stores hook input. File edits
retain native permission handling.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, Mapping, TextIO

from . import hooks
from .state import Store

EVENTS = frozenset({'sessionStart', 'subagentStart', 'preToolUse', 'agentStop', 'subagentStop'})
SHELL_TOOLS = frozenset({'bash', 'powershell'})


def _deny(reason: str) -> dict[str, str]:
    return {'permissionDecision': 'deny', 'permissionDecisionReason': 'Constellation: ' + reason}


def _identity(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Keep the native parent session separate from an explicitly supplied child."""
    session = payload.get('sessionId')
    child = payload.get('agentId')
    if not isinstance(session, str) or not session.strip():
        raise ValueError('A native sessionId is required')
    if 'agentId' in payload and (not isinstance(child, str) or not child.strip()):
        raise ValueError('A supplied agentId must be a nonempty native identifier')
    if not child and any(payload.get(field) for field in ('agentType', 'parentAgentId')):
        raise ValueError('A subagent event must carry its own agentId')
    return {'session_id': session, 'agent_id': child or session, 'cwd': payload.get('cwd')}


def _arguments(value: Any) -> Mapping[str, Any]:
    """Decode native object arguments or their JSON string representation."""
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError('Expected structured tool arguments')
    return value


def pre_tool(payload: Mapping[str, Any], store: Store | None = None) -> dict[str, Any]:
    """Check Copilot shell commands and defer all file edits to the client.

    Args:
        payload: A camelCase Copilot preToolUse event.
        store: Optional ledger retained for callers of the hook API.

    Returns:
        A native denial for a blocked shell command or malformed event, or an
        empty object preserving the client's permission flow.
    """
    tool = payload.get('toolName')
    if not isinstance(tool, str) or not tool:
        return _deny('Missing native toolName')
    if tool not in SHELL_TOOLS:
        return {}
    try:
        arguments = _arguments(payload.get('toolArgs'))
    except (ValueError, TypeError):
        return _deny('Cannot interpret the native shell arguments.')
    command = arguments.get('command')
    if not isinstance(command, str):
        return _deny('Shell tool lacks a command string')
    reason = hooks.destructive_command_reason(command)
    return _deny(reason) if reason else {}


def _pending(payload: Mapping[str, Any], store: Store | None) -> list[dict[str, Any]]:
    """Select only tasks associated with the supplied native session and actor."""
    native = _identity(payload)
    session, actor = native['session_id'], native['agent_id']
    return [task for task in hooks._active(store)
            if hooks._participates(task, session, hooks._actor(task, session, actor))]


def _task_names(tasks: list[dict[str, Any]]) -> str:
    return ', '.join(task['id'] for task in tasks[:8])


def start_context(payload: Mapping[str, Any], *, subagent: bool = False,
                  store: Store | None = None) -> dict[str, str]:
    """Give the coordinator its review workflow and each worker its handoff.

    Args:
        payload: A native Copilot start event. Only routing fields are used.
        subagent: True for the dedicated subagentStart event. A sessionStart
            carrying child identity also receives worker guidance.
        store: Optional read-only source of pending task reminders.

    Returns:
        Context for the native agent. The coordinator uses its own delegation
        tool. Review guidance is available even if the ledger cannot be read.
    """
    source = Path(__file__).resolve().parents[1]
    context = (f'Constellation source: {source}. Read its README and the applicable project profile. '
               'Edit requested files directly using native permissions. Local edits require no task registration. '
               'Follow the shared engineering rules for readable code and focused testing. '
               'Do not read or archive transcripts for this workflow.')
    child = subagent or any(field in payload for field in ('agentId', 'agentType', 'parentAgentId'))
    if child:
        context += ' Complete your assignment and return files, findings, evidence and limits to the coordinator.'
        if subagent:
            return {'additionalContext': context}
    else:
        context += ' ' + hooks.COORDINATOR_REVIEW_GUIDANCE

    try:
        tasks = _pending(payload, store)
    except (ValueError, OSError, KeyError, TypeError):
        return {'additionalContext': context + ' Pending task information is unavailable.'}
    if tasks:
        context += ' Resume associated local tasks: ' + _task_names(tasks) + '.'
    return {'additionalContext': context}


def agent_stop(payload: Mapping[str, Any], store: Store | None = None) -> dict[str, Any]:
    """Reuse the shared one-continuation reminder without certifying completion."""
    normalized = {**_identity(payload), 'stop_hook_active': payload.get('stop_hook_active') is True}
    result = hooks.stop(normalized, store)
    if result.get('decision') == 'block':
        return {'decision': 'block', 'reason': result['reason']}
    return {}


def subagent_stop(payload: Mapping[str, Any], store: Store | None = None) -> dict[str, str]:
    """Attach an honest handoff status; a child never waits for its parent's review.

    The original response is preserved verbatim and never written to disk. A
    pending task is normal when an author finishes: review and integration belong
    to the coordinator, so blocking the child here would create a dependency loop.
    """
    if not isinstance(payload.get('agentId'), str) or not payload['agentId']:
        return {}
    tasks = _pending(payload, store)
    response = payload.get('response')
    if not tasks or not isinstance(response, str):
        return {}
    status = ('Constellation handoff: ' + _task_names(tasks) + ' remains open. '
              'This response is not approval. The coordinator must integrate the candidate, '
              'record permitted checks and obtain independent review before completion.')
    return {'modifiedResponse': status + '\n\n' + response}


def main(event: str, stdin: TextIO | None = None) -> int:
    """Handle one documented camelCase event and emit a single JSON object.

    Malformed pre-tool input denies execution. Lifecycle errors are reported on
    stderr without blocking a recovery conversation or exposing payload data.
    """
    if event not in EVENTS:
        raise ValueError('Unsupported Copilot hook event')
    try:
        payload = json.load(stdin or sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError('Hook input must be an object')
        if event == 'preToolUse':
            result = pre_tool(payload)
        elif event in {'sessionStart', 'subagentStart'}:
            result = start_context(payload, subagent=event == 'subagentStart')
        elif event == 'agentStop':
            result = agent_stop(payload)
        else:
            result = subagent_stop(payload)
    except (ValueError, OSError, KeyError, TypeError):
        if event == 'preToolUse':
            result = _deny('Malformed native hook input')
        else:
            result = {}
            print('Constellation could not inspect this lifecycle event; no completion is certified.', file=sys.stderr)
    print(json.dumps(result))
    return 0
