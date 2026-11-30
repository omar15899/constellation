# Workspace templates

The existing `scripts/bootstrap_repo.sh` consumes this bundle. The
[workspace instructions](../../AGENTS.md)
defines the current repository discovery, ownership and bootstrap procedure.

| File | Purpose |
| --- | --- |
| `CLAUDE.md.template` | Project instructions with local placeholders. |
| `importlinter.template` | Tier-discipline starting contract for a QuantOS lab. |
| `lint.yml.template` | Existing lint workflow template; installation or activation requires the owner's applicable policy. |

Templates are copied verbatim by the bootstrap script. Resolve every
placeholder and inspect the generated files before applying them.

Keep templates small and domain-specific. Never include secrets, credentials,
private conversation data or automatic publication steps.
