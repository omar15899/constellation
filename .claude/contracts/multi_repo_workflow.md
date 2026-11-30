# Multi-repository workflow

A multi-repository change affects separate git histories. Identify each affected
root, read its local contracts and inspect existing changes. Explain why each
root must change and coordinate independent work through the active client.
Providers precede consumers, including fractional tiers and Tier 4.

Run checks for the changed behavior in each repository and at affected boundaries.
Repair failures without bypassing gates. A dirty tree is not by itself a failed
result, and implementation does not imply authorization to commit or publish.

When commits are in scope, follow the target's instructions and the
[cross-repo rules](../policies/cross_repo_commits.md). Use
[commit-research](../commands/commit-research.md) with explicit repository and
scope selection. One commit belongs to one repository and logical change.
Push only under established authority and its branch/policy checks.

Report per-repository changes, executed validation and limitations. Include commit
hashes and push outcomes only when those actions were performed. Preserve task
state needed to resume interrupted work without copying transcripts or private logs.
No required ledger entry or fixed report matrix applies to every ordinary edit.
