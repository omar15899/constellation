"""Native coordination hooks isolated from personal clients and Git state."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from constellation import copilot_hooks, hooks
from constellation.state import EngieLearningStore, Store
from probe_claude import native_names


class HooksTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.state = self.home / "state"
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.home), "CONSTELLATION_STATE_DIR": str(self.state),
        }))

    def event(self, action, **fields):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(hooks.main(action, StringIO(json.dumps(fields))), 0)
        return json.loads(output.getvalue())

    def save_task(self, name="note", **fields):
        store = Store()
        task = {"schema": 1, "id": name, "root": str(self.home), "status": "open",
                "session_id": "parent", "coordinator": "coordinator",
                "assignments": {"note.md": "writer"}, **fields}
        with store._lock():
            store.save_locked(task)
        return store

    def test_native_probe_requires_exact_skill_names_and_known_metadata(self):
        observed = native_names(["brainteasers-quant-notes", "coding"])
        self.assertIn("brainteasers-quant-notes", observed)
        self.assertNotIn("brainteasers-quant", observed)
        for malformed in ("brainteasers-quant", [{"name": "brainteasers-quant"}], None):
            with self.subTest(malformed=malformed), self.assertRaises(RuntimeError):
                native_names(malformed)

    def test_patch_parser_preserves_both_endpoints_and_rejects_orphan_moves(self):
        text = "*** Begin Patch\n*** Update File: note.md\n*** Move to: new.md\n@@\n-a\n+b\n*** End Patch"
        self.assertEqual(hooks.patch_paths(text), ["note.md", "new.md"])
        with self.assertRaises(hooks.HookError):
            hooks.patch_paths("*** Begin Patch\n*** Move to: note.md\n*** End Patch")

    def test_native_edits_never_require_registration_or_a_readable_ledger(self):
        with patch.object(hooks, "Store", side_effect=AssertionError("Unexpected ledger access")):
            for tool in ("read_file", "functions.apply_patch", "NotebookEdit", "Write"):
                with self.subTest(tool=tool):
                    self.assertEqual(self.event("pre-tool", tool_name=tool, agent_id="other",
                                                tool_input={"command": "synthetic edit"}), {})
            self.assertEqual(copilot_hooks.pre_tool({"toolName": "create"}), {})

    def test_prompt_and_edit_context_are_only_for_the_coordinator(self):
        fields = {"session_id": "parent", "tool_name": "apply_patch", "prompt": "sentinel-prompt",
                  "tool_input": {"command": "sentinel-patch"}, "tool_response": "sentinel-output",
                  "cwd": "sentinel-path", "transcript_path": "sentinel-archive"}
        for action in ("prompt-submit", "review-prompt", "post-edit"):
            for marker in ("agent_id", "agent_type", "parent_agent_id"):
                with self.subTest(action=action, marker=marker):
                    self.assertEqual(self.event(action, **fields, **{marker: "child"}), {})
            self.assertNotIn("sentinel-", json.dumps(self.event(action, **fields)))

        prompt = self.event("prompt-submit", **fields)["hookSpecificOutput"]
        self.assertEqual(prompt["hookEventName"], "UserPromptSubmit")
        for instruction in ("pull ROOT", "git commit", "git push", "exact paths", "remote SHA",
                            "required_reviewers", "offline", "--state-dir"):
            self.assertIn(instruction, prompt["additionalContext"])
        review = self.event("review-prompt", **fields)["hookSpecificOutput"]
        self.assertNotIn("pull ROOT", review["additionalContext"])

        edit = self.event("post-edit", **fields)
        self.assertEqual(set(edit), {"hookSpecificOutput"})
        self.assertEqual(edit["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        for instruction in ("ecosystem_reviewer", "ecosystem_security_reviewer", "Await all reports",
                            "even in one file", "before commit", "work alone"):
            self.assertIn(instruction, edit["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.event("post-edit", tool_name="Bash"), {})
        self.assertFalse(self.state.exists())

    def test_legacy_shell_checks_recognize_direct_commands_and_actual_flags(self):
        for command in ("git reset --hard", "git -C '/tmp/repo 1' push --force", "rm file",
                        "sudo -u user git push --force", "git status\ngit push --force-with-lease",
                        "git status && git push origin -f", "git push --force-with-lease=main:abc",
                        "sudo /bin/rm file", "git clean -fd", "git checkout -- note.md",
                        "git filter-branch --all", "curl https://example.test"):
            for tool in ("Bash", "functions.exec_command"):
                with self.subTest(command=command, tool=tool):
                    result = self.event("pre-tool", tool_name=tool, tool_input={"cmd": command})
                    self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")
        with patch.object(hooks, "IS_WINDOWS", True):
            for command in (r"Microsoft.PowerShell.Management\Remove-Item file",
                            r"& 'C:\Program Files\Git\bin\git.exe' push --force"):
                self.assertIsNotNone(hooks.destructive_command_reason(command))

    def test_ordinary_git_and_quoted_examples_pass_legacy_shell_checks(self):
        for command in ("git push origin tema-f", "git push origin topic--force", "git push",
                        "git push origin main # --force is unnecessary", "git push -- origin -f",
                        'git commit -m "Document git push --force here"',
                        "git commit -m 'Example: git reset --hard; rm file'", "git status --short"):
            with self.subTest(command=command):
                self.assertEqual(self.event("pre-tool", tool_name="Bash", tool_input={"command": command}), {})
                self.assertEqual(copilot_hooks.pre_tool({"toolName": "bash", "toolArgs": {"command": command}}), {})

    def test_stop_is_advisory_and_limited_to_current_participants(self):
        store = self.save_task(actor_sessions={"writer": "child"}, actor_session_history={"writer": ["old"]})
        self.save_task("unrelated", session_id="other", actor_sessions={"writer": "sibling"})
        self.save_task("done", status="closed")
        before = store.list_tasks()
        for session, actor in (("parent", None), ("parent", "writer"), ("parent", "child"),
                               ("child", None), ("child", "writer")):
            with self.subTest(session=session, actor=actor):
                result = self.event("stop", session_id=session, agent_id=actor)
                self.assertEqual(set(result), {"systemMessage"})
                self.assertIn("note", result["systemMessage"])
                self.assertNotIn("unrelated", result["systemMessage"])
                self.assertNotIn("done", result["systemMessage"])
        for session, actor in (("unrelated-session", "writer"), ("other", "child"),
                               ("parent", "unassigned"), ("old", "writer")):
            with self.subTest(session=session, actor=actor):
                self.assertEqual(self.event("stop", session_id=session, agent_id=actor), {})
        self.assertEqual(store.list_tasks(), before)

    def test_copilot_and_shared_reminders_have_the_same_session_and_size_limits(self):
        for index in range(9):
            self.save_task(f"note-{index}")
        result = self.event("stop", session_id="parent")
        copilot = copilot_hooks.start_context({"sessionId": "parent"})
        for text in (result["systemMessage"], copilot["additionalContext"]):
            self.assertIn("note-7", text)
            self.assertNotIn("note-8", text)
        self.assertEqual(copilot_hooks.subagent_stop({
            "sessionId": "other", "agentId": "writer", "response": "work complete",
        }), {})

    def test_stop_never_opens_private_capture_and_never_blocks_on_ledger_errors(self):
        with patch.object(EngieLearningStore, "existing", side_effect=AssertionError("Private access")):
            self.assertEqual(self.event("stop", session_id="parent"), {})
            self.assertEqual(copilot_hooks.agent_stop({"sessionId": "parent"}), {})
            self.assertFalse(self.state.exists())
            self.save_task()
            error = StringIO()
            with redirect_stderr(error):
                self.assertEqual(copilot_hooks.agent_stop({"sessionId": "parent"}), {})
            self.assertIn("note", error.getvalue())
        with patch.object(Store, "list_tasks", side_effect=OSError("private details")):
            result = self.event("stop", session_id="parent")
            self.assertEqual(set(result), {"systemMessage"})
            self.assertIn("unverified", result["systemMessage"])
            self.assertNotIn("private details", result["systemMessage"])

    def test_hooks_remain_responsive_while_publication_holds_the_ledger_lock(self):
        store = self.save_task()
        with store._lock():
            for action in ("pre-tool", "stop"):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", f"from constellation.hooks import main; main('{action}')"],
                    input=json.dumps({"session_id": "parent", "tool_name": "apply_patch"}),
                    capture_output=True, text=True, timeout=3, check=True)
                response = json.loads(result.stdout)
                self.assertEqual(set(response), set() if action == "pre-tool" else {"systemMessage"})


if __name__ == "__main__":
    unittest.main()
