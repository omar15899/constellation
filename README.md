# Constellation

One source for Omar's eight agents, skills and change contracts. Codex, Claude
and GitHub Copilot select tools and run native subagents; Constellation records
ownership, evidence, review and publication. Consultations need no task record.

```text
Constellation/
├── constellation.py       # common command entry
├── constellation/         # ledger, Git, hooks and reversible installation
├── agents/                # eight canonical English definitions
├── skills/                # methods and resources grouped by owner
├── profiles/              # project constraints and native client guides
├── instructions/          # shared working contract
├── resources/automations/ # integration code, separate from skill discovery
├── git-hooks/             # compatibility hooks for earlier installations
├── tests/                 # existing suites and focused regressions
├── resource-inventory.json
└── migration.py           # inventory, preservation and explicit retirement
```

## Methods and project workflows

The library has 19 maintained skills. Only the five general methods are installed
globally; each project receives its own workflows. Repository constraints belong
in `profiles/`, and the eight agents supply working roles rather than additional
skills for planning, logging, routing or review.
Existing native enable/disable preferences still apply to installed entries.

| Scope | Skills |
| --- | --- |
| General | `coding`, `mathematics`, `quant-research`, `writter`, `teach-from-first-principles` |
| OmarOS | `fast-finder`, `engie-learning`, `ng-diario`, `brainteasers-quant`, `brainteasers-quant-notes`, `doc-forge`, `educational-video-script-architect`, `git-history-reviewer` |
| KarimSpecificCase | `gs-interface-editor` |
| tradinginterface | `component-builder` |
| Sweeplab | `pde-intake`, `pde-results-review` |
| Scilux | `scilux-lessons`, `scilux-documents` |

Use the owner's profile for lab rules and cross-repository work. Document-format,
design and skill-authoring tools remain with their native providers; their
availability depends on the client. Constellation does not maintain copied
provider catalogues or old slash-command aliases.

The [automation map](profiles/automations.md) identifies integration code and
its consumers. Automations do not appear as skills or start because this source
is installed. Private client databases, task records and receipts are runtime
data, not another source of instructions.

## Install

Use Python 3.11+, Git and the client you want to configure. Keep the Constellation
checkout or extracted source package in a stable location outside client homes.
Run the installer with `python3 constellation.py` on macOS or Linux and
`py -3 .\constellation.py` in Windows PowerShell.
On macOS, some shells select Apple's older `/usr/bin/python3`. The entry point
checks `/opt/homebrew/bin/python3` and `/usr/local/bin/python3` in that order
and restarts with a verified Python 3.11+ in isolated mode. A supported
interpreter runs directly. You can also invoke a specific Python by absolute path.
On Windows, put Git for Windows on your `PATH` or set `CONSTELLATION_GIT` to
the absolute path of its `git.exe`.

| Client | Installer selection | Platform |
| --- | --- | --- |
| Codex | `--client codex` | Windows, macOS, Linux |
| Claude Code | `--client claude` | Windows, macOS, Linux |
| GitHub Copilot CLI | `--client copilot` | Windows, macOS, Linux |
| GitHub Copilot in Microsoft Visual Studio | `--client visual-studio` | Windows |

Use a native client version that supports the capabilities you need. From this
checkout, preview the CLI client configuration and apply it after inspecting
the proposed writes and conflicts.

```sh
python3 constellation.py install
python3 constellation.py install --apply
```

The default `all` selection includes Codex, Claude Code and Copilot CLI and can
touch registered projects. To set up Copilot inside Visual Studio, select the
repository or the personal agents directory configured in the IDE. For example,
from this checkout in PowerShell, with the exact root of a local Git repository:

```powershell
py -3 .\constellation.py install --client visual-studio --project-root 'C:\Projects\Example'
py -3 .\constellation.py install --client visual-studio --project-root 'C:\Projects\Example' --apply
```

See the [Visual Studio guide](profiles/visual-studio.md) for personal discovery,
available versions and verification inside Copilot Chat. Client trust,
authentication, model choice and personal preferences are managed in the client.

On macOS and Linux, the CLI installers use links for shared resources. The
Windows CLI installers and Visual Studio target produce regular files and skill
directories. Reinstall after editing canonical resources. The installer records
private rollback receipts and reports existing entries that need attention.
The installer preserves each repository's Git hook configuration on every
platform. Earlier installations may still point `core.hooksPath` at this
checkout's `git-hooks/`. After updating the checkout, those entries pass
ordinary Git operations through to the project's retained validators.
The original installation receipt records the previous hook configuration
for rollback.
On Windows, an installation and its receipt need to be on the same local
volume. Select `install --state-dir` on the target volume if necessary.

The [Claude guide](profiles/claude.md) and [Copilot CLI guide](profiles/copilot.md)
describe native discovery and hook admission. The [automation map](profiles/automations.md)
describes separately installed integrations.

### Projects on another machine

The shared registry in `profiles/projects.json` defines project IDs, policies and
profiles. Bind IDs to an exact local checkout with a private `projects.json`.
On Windows the default location is `%LOCALAPPDATA%\Constellation\projects.json`.
On macOS and Linux it is `~/.local/state/constellation/projects.json`.
Let the installer create a new private state directory on the first installation,
then add the registry if needed. To register projects before the first
installation, store the file in a private location and set
`CONSTELLATION_PROJECTS_FILE` to its absolute path. The installer and tooling in
native client sessions need the same mapping.

```json
{
  "projects": {
    "sweeplab": "D:/Projects/Sweeplab",
    "scilux": "D:/Projects/Scilux"
  }
}
```

Use the actual paths on your machine. Existing matching legacy registrations are
retained. Constellation binds its own project automatically when its source is a
Git checkout. Resolve legacy path examples in project profiles against the
actual local project root.
General skills work across unrelated repositories. Project skills are installed
only for their registered owners. Their resources may require project data,
additional libraries or operating-system tools.

Set `CONSTELLATION_SKILL_PYTHON` to the absolute path of a Python interpreter with
a skill's dependencies. Otherwise `skill-run` uses a configured group interpreter
when available, or the Python running Constellation. OmarOS Fast Finder, ENGIE
learning capture, and the Brainteasers production and course scripts rely on
POSIX filesystem primitives. Use those scripts from macOS or Linux. Their skill
documents and other resources are part of the shared catalogue on Windows.

`python3 constellation.py docs --provider copilot verify` checks local reference
integrity; `search TEXT` searches and `refresh` explicitly downloads current
official pages. Providers are `codex`, `claude`, `copilot` and `all`.
The documentation snapshot tool currently requires macOS or Linux.

## Engineering and parallel review

For a substantive change, ask for the outcome in ordinary language. The
coordinator should commission an independent review in the same conversation,
resolve material findings and return the checked result. An explicit request
to work alone takes precedence. A simple lookup or spelling correction can
usually be completed directly.

### How reviewers are dispatched

| Client | How the coordinator receives the instruction |
| --- | --- |
| Codex and Claude Code | The installed `UserPromptSubmit` hook supplies the review instruction when the user submits a prompt. |
| GitHub Copilot CLI | The installed `sessionStart` hook supplies the instruction for the session. The coordinator applies it as each task arrives. |
| Microsoft Visual Studio | The installer supplies the shared instructions and role definitions. Delegation depends on the tools available in the IDE session. |

The hook sends guidance. The coordinator interprets the request and calls the
client's native delegation tool. Workers return their result to the coordinator,
who owns further assignments. Local review also works outside a tracked task.
To activate hook guidance, an installed client must admit the hook and expose
delegation to the coordinator. If delegation is unavailable, the coordinator
continues the authorized work, describes the checks it could perform and
identifies the outstanding independent review. If the user chose the tracked
publication workflow, its approval remains pending.

### From request to reviewed result

1. **Describe what success looks like.** Identify the caller, expected outcome
   and constraints. A coordinator can implement a small change itself. For
   independent pieces, delegate each to an author with a clear deliverable
   and exclusive responsibility for the assigned files. Independent investigation
   can run alongside implementation.
2. **Choose the review question.** A correctness and readability review belongs
   to `ecosystem_reviewer`. Add `ecosystem_security_reviewer` when changes to
   permissions, private data or publication need a separate examination. Use
   `ecosystem_counterexample` for a mathematical claim with significant boundary
   cases. Give each role a distinct question and inherit the session's model
   and reasoning effort within the client's limits.
3. **Send the integrated candidate.** Wait for the authors, inspect their
   changes, and run the checks permitted by the owner. Give each reviewer the
   requirement, exact files, version, entry points, and observed check results.
   With a tracked task, take `gate.fingerprint` from `status TASK`. For a local
   change outside the ledger, identify the exact version by a digest of the
   reviewed content or another stable reference covering the changes. Multiple
   reviewers can read the same candidate concurrently.
4. **Collect the results before delivery.** Each reviewer returns its native
   identity, examined version, scope, evidence, and any issues or limits. For
   each issue, request a location, a concrete scenario and the observed or
   reasoned consequence. The coordinator awaits every commissioned review. On
   a follow-up, reuse a pending assignment or completed review when both its
   scope and version still match. In a tracked task with automatic publication,
   the first eligible approval can
   publish, so collect the reports and resolve outstanding findings before
   submitting an approving verdict.
5. **Verify a correction.** The author corrects the implementation or explains
   why a finding does not apply. An `ecosystem_verifier` distinct from both the
   author and the finder examines that claim. After any edit, repeat the
   relevant checks and commission review of the revised candidate before
   delivery. A verdict applies to the version its reviewer examined.

For example, suppose an importer must accept an optional column while
continuing to read old files. The coordinator can assign one author the reader
and ask a reviewer to trace the public import command with the old header,
the extended header, and a malformed row. If the reviewer finds
that the reader drops the last field when the column is absent, their report
should identify the row shape, the affected branch and the resulting record.
After the author corrects that branch, a separate verifier follows the same
input through the correction. The final report names the supported inputs
examined and whether the importer actually ran.

### What readable implementation means here

Start at the public entry point and reuse the component that owns the behavior.
In the importer example, look for the project's existing CSV reader before
introducing a new parser. For ordinary CSV input, Python's `csv` module
already handles quoted fields and escaped delimiters. Prefer the standard
library when it delivers the same behavior with comparable time and memory
use for the expected workload. Use a third-party library when it brings a
concrete benefit, such as a required file format, better numerical accuracy
or a measured speedup. Weigh that benefit against the cost of maintaining
the dependency. Use names from the domain and keep state changes visible.

Document the contract where a caller or maintainer needs it. A reader
docstring should explain accepted headers, the outcome for a malformed row,
and whether earlier rows may already have been written when an error occurs.
Use Google Style for public and nontrivial Python APIs. Put a worked example
in the user guide when it clarifies an interface, and explain consequential
design choices alongside the code. Follow the owner's rules for test work.
Distinguish source inspection, executed checks and behavior observed in the
client when reporting the result.

## Work

### Local edits

Use the native client to edit any file at any path the session and operating
system allow, including files outside a Git checkout. Local editing needs no
Constellation contract, author registration or ledger. A client running in
YOLO mode uses its own permission settings.

### Ordinary Git commits and pushes

Use `git commit` and `git push` directly in any repository where you have
permission. Both commands are available with or without a Constellation task,
ledger or recorded approval. Git runs the project's own hooks and the remote
applies its access and branch rules. When the client supports delegation,
the coordinator requests independent review for substantive changes.
If you want Constellation to record the checks,
bind an approval to an exact set of changes and publish that version, choose
the [tracked publication workflow](#tracking-a-task-and-publishing).

If Codex reports that its execution policy forbids a direct push, inspect
the rule files loaded by that client. For example, to check a personal rule
file locally, run `codex execpolicy check --rules PATH -- git push origin main`.
Supply each applicable file with its own `--rules` option. Codex loads rule
changes on restart. [Codex rules](https://developers.openai.com/codex/rules)

### Starting a repository change from a prompt

In local Codex sessions, `UserPromptSubmit` gives the agent the Git workflow
for changes to OmarOS and repositories in Omar's GitHub workspace. The agent
selects each checkout from the request. For example, a prompt opened in
`GitHub` can name a child repository whose branch and index it should use.
Before beginning new online work, run this command from the Constellation
checkout with Python 3.11 or later:

```sh
python3 constellation.py pull /absolute/path/to/the/repository
```

The command uses the checked-out branch's configured upstream and can advance
it by fast-forward. Its JSON result reports whether it updated the checkout,
found it current or ahead, or skipped it and why. If local edits prevent an
update, retain them and continue work compatible with the current checkout.
Consultations and offline requests need no synchronization.

In ChatGPT Work on the desktop, use a local-only thread with access to the
target checkout. The tracked Git workflow also needs Git and the task ledger. Local command hooks require
both orchestration and execution on the device. Review the new hook in
`Settings > Hooks` on desktop or through `/hooks` in Codex CLI. The hook
supplies the absolute interpreter and script paths for every Constellation
command, so the agent can run it from any of the selected folders.
Installations with a custom shared ledger also supply the quoted
`--state-dir` prefix for `pull`, `save-note`, `deliver-local` and the task lifecycle. Git runs
through the agent's tools under the session's filesystem and network
permissions. See the [native hooks guide](https://learn.chatgpt.com/docs/hooks).

When Omar requests a change in his own repository, he authorizes committing
and pushing the requested files to its established
remote and branch as part of that task. Apply the owner's local instructions
and resolve an unknown owner or destination before publication. Other owners
require their own publication authorization. Private and local-only deliveries
stay local, including new local knowledge notes saved with `save-note`.

### Saving local notes

On macOS and Linux, the optional `save-note` command creates a new local
Markdown note in OmarOS from UTF-8 content on stdin.

```sh
python3 constellation.py save-note 06_Knowledge_Base/Mathematics/Finance/new_note.md < new_note.md
```

Use it for an ordinary note in an existing folder under `06_Knowledge_Base/`.
The command checks the initialized shared ledger in read-only mode and creates
the new file atomically. It reports a conflict if an unfinished task owns the
path or a file already exists there. Complete the note's metadata before saving.
Private ENGIE learning uses its dedicated capture workflow.

### Delivering local files with a read-only ledger

On macOS or Linux, a request to deliver a new file or folder authorizes the
local copy, including inside OmarOS. The optional `deliver-local` command
checks reservations before copying. For example, if a
user asks for selected attachments in a new folder, prepare just those files
in a temporary directory accessible to the session. For an archive, inspect
the entries and extract the requested regular files inside that directory.

```sh
python3 constellation.py deliver-local /absolute/path/to/checkout /tmp/prepared-files project/Presentation
```

The destination is relative to the exact Git owner. Its parent directory
must exist. Constellation checks the initialized shared ledger with read
access and creates the requested new file or directory. A successful result
reports the destination and file count. An existing destination or an
overlapping reservation stops the copy. The operation is local and uses
the session's own filesystem permissions. A later publication follows the
owner's ordinary reviewed workflow.

### Tracking a task and publishing

To publish through Constellation or explicitly track a local task, read the owner's profile and open a contract
with **exact file paths** and real native author IDs. One contract per Git
owner permits work in several repositories without sharing indexes.

```sh
python3 constellation.py begin example < contract.json
python3 constellation.py check example whitespace -- git diff --check
python3 constellation.py status example
python3 constellation.py review example < review.json
python3 constellation.py publish example 'Describe the change'
```

`contract.json` contains `root`, `requirement`, `coordinator`, `session_id`,
`assignments` (path to native author ID) and `required_checks` (for example,
`["whitespace"]`). Select checks appropriate to the change; whitespace alone
establishes no behavioral correctness. Use `mode: "local"` for a local deliverable
and close it with `finish` after checks and independent review. The default
publication mode freezes the Git destination. Record the authorized scope and
established destination when opening a task for publication.

For automatic publication, include `mode: "publish"` and a
`publication_message` in the authorized task contract. Once all required checks
are current, recording independent approval with `review` creates the commit,
pushes to the declared destination, and verifies its remote SHA. Reviewers can
record a rejection or approve while checks are still pending. The automatic
publication runs on an approval of the current candidate when the gate is ready.

Use `publish TASK MESSAGE` for one-step publication after review when a contract
has no publication message. Use `publish TASK` to resume with the stored message
or retry an already created commit. `commit` and `push` remain available as
individual commands. A remote failure leaves the review and any local commit
available for retry. Complete a pending publication before another task moves
its local branch or the exact same remote ref.

When hooks supply a UUID and the catalog supplies a canonical name,
`actor_sessions` associates them within the task. This is routing, not
authentication. `session_id` identifies the parent and `agent_id` the child;
Copilot uses the corresponding camelCase fields. Record both for tracked tasks.
Reviews contain `reviewer`, `evidence`, `verdict` and `expected_fingerprint`, read
before review. Reviewers differ from authors and the coordinator. Later changes
to content or evidence invalidate approval.

Record curated milestones with `checkpoint` and `{"summary":"..."}`. To correct
or transfer ownership, `assign` accepts `path`, `author` and `reason`; it retains
previous authors and invalidates stale evidence. Use the ID returned by the
native tool, not an inherited environment ID. Private records live under
`~/.local/state/constellation` on macOS and Linux and
`%LOCALAPPDATA%\Constellation` on Windows. They contain neither conversations nor
tool output.

Shared client hooks leave file edits to the client and inspect recognized
shell commands. Stop hooks report pending work. For tracked publication,
Constellation checks the candidate tree, outgoing commits and exact destination,
preserves foreign staged work and confirms the remote SHA. Recorded identities
let it check that the reviewer and author are distinct.

An unrelated change can be published when private entries already exist at the
destination. Each outgoing commit must preserve the exact path, Git mode and
object ID of any private entry it retains. A new branch starts with an empty
baseline. Private files remain ineligible for publication scope except for
explicit index-only removals.

The Notes/Reminders monitor preserves its three local snapshots using exact
receipts, hashes and indexes; this automation does not authorize a push.

### Publish existing work and remove private tracking

Existing staging remains outside a task by default. When the user authorizes
publishing that work, the contract's `policy` can declare three exact path lists:

- `adopt_staged_paths` includes owned staged paths. Publication uses the current
  worktree version; the reviewed fingerprint also binds the staged object IDs
  and modes. A private index backup and local recovery ref retain the previous
  staging before the owned entries change. Foreign staging remains untouched.
- `remove_paths` removes owned tracked paths from the candidate and index without
  reading or deleting their local files. This supports private-data cleanup and
  removal of old tracked descendants beneath a replacement skill link. Paths
  may be tracked in HEAD or only in the index.
- `symlink_paths` permits owned leaf links. Review binds the link target text,
  without following it. Other paths cannot traverse a link; every removed
  descendant of a replacement directory must have explicit ownership.

These options require declared ownership and independent review. The same
destination checks apply when these options are used. Source templates named
`.env.example` are distinguished from environment secrets; private parent
directories and project restrictions still apply. Browser captures and daemon
output remain private runtime data. Keep removed local data ignored in its
owning repository so a later task cannot accidentally propose it again.

## Recover or roll back

After an interrupted publication, retry `python3 constellation.py publish example`.
Use `recover example` to inspect and reconcile a staged publication separately.
When the remote already contains the intended commit, the workflow verifies that
same SHA. A changed destination or divergence blocks publication. Checks and
reviews remain frozen during publication. If the remote confirms the commit but
local scoped edits remain, run fresh checks and obtain review to publish them
in the same task. If you restore those paths to the verified version, retry
`publish` to close the task with its original receipt. Recovery preserves the
prior publication and local edits.

Use `python3 constellation.py install --rollback RECEIPT` to reverse installation.
Receipts stay outside Git; rollback rejects later edits. Historical retirement
has an exact manifest and private backup. Recover versioned content from Git and
local state from that backup. Retain receipts and history while recovery may be
needed.
