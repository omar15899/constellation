# Claude with Constellation

Claude runs the tools and native subagents. Constellation supplies the shared
instructions, eight agent definitions, skills and the reviewed Git
workflow. Each machine uses its local Constellation checkout as the source.

## What belongs where

| Location | Responsibility |
| --- | --- |
| `Constellation/agents/*.toml` | The eight canonical roles, also used by Codex. |
| `Constellation/skills/` | Shared skill instructions and their resources, grouped by owner. |
| `Constellation/constellation/` | Installation, task records, hook decisions and Git publication. |
| `Constellation/profiles/` | Client guidance and each repository's domain boundaries. |
| `~/.claude/CLAUDE.md` | Small global import of shared instructions and this guide. |
| `~/.claude/agents/` | Native discovery links to generated Claude Markdown adapters. |
| `~/.claude/skills/` | Links to shared core skills; provider-managed skills remain provider-owned. |
| `<project>/.claude/skills/` | Links to that project's central skills. |
| `<project>/CLAUDE.md` | Project imports and any specific domain guidance. |
| `~/.claude/settings.json` | Claude preferences, permissions, plugins and native hook registrations. |
| `~/.local/state/constellation/` | Private task evidence, generated adapters, installation receipts and recovery. |

The generated Markdown files are adapters, not another set of agent definitions.
Edit the TOML source, then run the installer. Claude inherits the selected model
and effort; Constellation does not change those settings or approve native trust.

Select `install --client claude` for the Claude Code target. Use
`py -3 .\constellation.py` in Windows PowerShell. Windows installs ordinary files
and directories and keeps private state under `%LOCALAPPDATA%\Constellation` by default.
The separate documentation snapshot tool requires macOS or Linux.

## Work through the common entry

Read the project's profile and applicable local `AGENTS.md` before changes.
Use Claude's native Agent tool for independent work, and record the returned
agent ID. A role name (`agent_type`) is not the unique running agent ID
(`agent_id`). The parent `session_id` is separate. Bind observed routing IDs to
the recorded native identity for tracked tasks. Local edits use Claude’s native
permissions and can proceed directly at any client-writable path.

The [common workflow](../README.md#work) defines `begin`, `check`, `review`,
`commit`, `push`, `recover` and `finish`. For tracked work, keep one task per Git owner and assign
exact files. Independent reviewers quote the current candidate fingerprint.
Use Git directly for authorized commits and pushes. The tracked Constellation
workflow is available when you want a publication receipt and recovery.
Domain preflight checks remain project-owned.
Declare the applicable domain checks in the task's `required_checks` before
publication. A native hook listening for `git commit` does not observe the
outer `constellation.py commit` command; preserved Git validators and explicit
candidate checks carry that obligation. A retained script alone is not proof
that it ran against the candidate.

`UserPromptSubmit` supplies the coordinator with the review workflow. For a
substantive change, Claude uses its Agent tool to commission an independent
review of the integrated candidate. When a background reviewer reports back,
the coordinator uses that result for the same candidate. The hook also fires
on some turns initiated by Claude itself. [Claude Code hook reference](https://code.claude.com/docs/en/hooks#userpromptsubmit)

`PreToolUse` checks known shell commands. Claude handles file and notebook
edit permissions. `Stop` reports associated unfinished shared tasks without
requesting another turn or opening the private ledger.
Git checks apply to the exact candidate and destination.
For project command filters, native `matcher` selects the tool name; a handler's
`if` selects its arguments, for example `matcher: "Bash"` with
`if: "Bash(git commit*)"`. Historical skill stage names describe responsibilities;
delegate them through the eight loaded roles instead of recreating retired agents.

## Install and inspect

```sh
python3 /Users/omarkhalil/GitHub/Constellation/constellation.py install
python3 /Users/omarkhalil/GitHub/Constellation/constellation.py install --apply
```

The preview identifies conflicts instead of silently replacing unknown agents,
skills or personal configuration. Installation retains private recovery receipts.
After installation, open a fresh Claude session and inspect `/agents`, `/skills`,
`/hooks`, `/memory` and `/status`. Review workspace/import trust in Claude when
it asks. A configuration file, unit test or isolated headless probe does not
establish trust in an existing interactive session.

To roll back one installation, use `constellation.py install --rollback RECEIPT`.
It rejects later changes instead of overwriting them. Old cleanup receipts and
recovered resources are historical evidence; they are not active configuration.

## Claude's local data

Keep credentials, `settings.local.json`, `projects/`, `sessions/`, `history.jsonl`,
`file-history/`, plans, jobs, daemon state, shell snapshots and provider plugin
data in the native home. They support authentication, continuity, recovery or
Claude features. They are not Constellation source and are not published.
The provider-owned `skills/synced/` directory is also separate from our skills.
When a synced skill shares a local name, the local skill keeps the short name;
the account version remains available as `/anthropic-skills:<name>`.
This installation covers local Claude Code. Cowork and cloud sessions use
account skills and do not read this machine's local skill directories.

SQLite files, when a client creates them, are structured local storage. A name
or version suffix alone does not make a database obsolete; its `-wal` and `-shm`
companions may be part of an active write. The Claude home inspected for this
migration contained no SQLite database files. Do not delete client state to
make the directory look smaller. Regenerable caches may return during use.

## Official documentation

The shared documentation utility lives at
`resources/automations/official_docs.py`. The local public snapshots stay in
`~/.claude/docs/official/` and `~/.codex/docs/official/`; their manifests record
the source URL, download date and hash.

```sh
python3 /Users/omarkhalil/GitHub/Constellation/constellation.py docs --provider claude verify
python3 /Users/omarkhalil/GitHub/Constellation/constellation.py docs --provider claude search 'subagent'
python3 /Users/omarkhalil/GitHub/Constellation/constellation.py docs --provider claude refresh
```

Only `refresh` downloads public documents. Hash verification checks local
integrity, not freshness. Consult the relevant current official page when a
native interface changes: [instructions](https://code.claude.com/docs/en/memory),
[skills](https://code.claude.com/docs/en/skills),
[subagents](https://code.claude.com/docs/en/sub-agents),
[hooks](https://code.claude.com/docs/en/hooks) and
[settings](https://code.claude.com/docs/en/settings).
