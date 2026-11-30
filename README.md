# Workspace de GitHub

`~/GitHub` contiene los repositorios de software de Omar y el contexto que
comparten. Cada repositorio conserva su historia, índice y reglas de publicación.

- [Inventario de repositorios](.claude/registry/repos.yaml)
- [Arquitectura y dependencias de QuantOS](QUANTOS.md)
- [Instrucciones del workspace](AGENTS.md)
- [Flujo entre repositorios](.claude/contracts/multi_repo_workflow.md)

Para inspeccionar un proyecto, usa `git -C RUTA rev-parse --show-toplevel` y
`git -C RUTA status --short --branch`. El diagnóstico local
`python3 .claude/scripts/doctor.py --repo RUTA` también muestra las comprobaciones
disponibles y señala problemas de configuración.

Esta configuración del workspace se versiona en la rama `codex/workspace`.
Cada repositorio hijo usa su remoto y la rama acordada para su cambio.
