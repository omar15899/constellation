# Sweeplab

Raíz: `/Users/omarkhalil/GitHub/Sweeplab`. Las rutas de este perfil se interpretan desde esa raíz.
Las reglas de dominio se conservan; versiones y comandos se contrastan con los archivos actuales.
Usa Git directamente para commit y push. El flujo con registro de evidencias está disponible en `constellation.py`.

## Arquitectura existente

- `src/`: biblioteca Firedrake/PETSc de SDC, restricciones, convergencia,
  sensibilidades, resultados y herramientas de repositorio. Exports lazy:
  los módulos puros no inicializan Firedrake/MPI.
- `labs/`: backends científicos, runners, renderizado y dossiers. Reutilización
  entre labs declarada en `dependencies.cross_lab` de `lab.yaml`, formando un DAG.
  Código reutilizable no importa runners, archivos retirados ni outputs.
- `packages/quant_sweep`: paquete Tier 1 con artefactos y referencia independiente
  de pricing backward-Euler/PSOR. No es el motor SDC; sólo consume su sustrato
  Tier 0. Conserva el contrato de `.importlinter`.
- `src/sweeplab_repo/run_store.py`: creación/finalización canónica. Los documentos
  originales del run conservan autoridad; los CSV son reconstruibles.

Lee [la arquitectura observada](../../Sweeplab/docs/architecture/lab_architecture.md),
[el contrato de investigación](../../Sweeplab/docs/scalable_research.md) y los consumidores
afectados. La visión genérica Design/Runner/Aggregator sigue siendo un objetivo.

## Invariantes y límites

Conserva SDC-first: cualquier elección de otro integrador lleva evaluación
explícita de compatibilidad. Los estudios numéricos de publicación usan MPI según
`CLAUDE.md`; pruebas, diagnósticos y baselines seriales conservan su función.
Las derivadas espaciales FE usan operadores FE, nunca diferencias finitas sobre
arrays de DOFs ordenados. Las sensibilidades con conjunto activo o política
congelados mantienen sus hipótesis y límites.

Los dividendos pendientes se aplican mediante un cursor y `dividend_is_due`,
compartido por primal y sensibilidad. No descartes un evento pendiente por una
segunda prueba de ventana con tolerancia distinta.

`RunContext` es una fachada del almacén canónico con IDs explícitos. Los estudios
poseen sus outputs; las funciones Black–Scholes reciben `raw_dir` y no crean runs
persistentes. La salida del contexto coordina writers y fallos antes del sello.
Las reservas simultáneas añaden `__rN`, sin sobrescrituras ni timestamps ficticios.

`finalize_run` es root-only, no colectivo; la creación propaga sus errores MPI.
Revisa todos los consumidores antes de convertir una operación en colectiva.
Los hashes de configuración/artefactos no prueban convergencia, reproducibilidad
del código sucio ni escalabilidad multinodo.

## Maintained methods and reports

Use [pde-intake](../skills/Sweeplab/pde-intake/SKILL.md) to establish the mathematical problem and numerical choices; use [pde-results-review](../skills/Sweeplab/pde-results-review/SKILL.md) to interpret existing evidence and prepare requested reports. These methods replace specialist routing, automatic documentation loops and separate report selectors.

Resolve report destinations through `labs._shared.reports.write_run_report` and the existing `RunPaths.reports_dir`; cross-run reports use `write_report`. The report index is maintained by `labs._shared.build_reports_index` at `outputs/_general/reports_index.md`. Do not create a second index or invent a timestamped run directory for analysis. Preserve authoritative run metadata and private raw logs.

For a scoped finding that changes maintained knowledge, consult `docs/known_issues.md`, `docs/numerical_validation.md`, `docs/american_option_methods.md` and the relevant architecture document. Record the observed change, evidence, limitations and related paths in the same task; do not launch a post-commit documentation/commit loop.

## Entorno y comprobaciones

Create, change or run tests only when Omar explicitly requests them. The commands below are references; record permitted checks and independent review, and leave an unauthorized test-dependent gate unmet.

La instalación local de Firedrake se encuentra en
`/Users/omarkhalil/Documents/Universidad/ImperialCollege/Project/programming/venv-firedrake`.
Verifica existencia y versiones; no copies la ruta a otras máquinas. El proyecto
raíz es virtual: `pip install -e .` no está soportado. `quant_sweep` mantiene su
entorno uv y dependencia local en `../Shared/packages/quant_substrate`.

Desde la raíz, fija threads BLAS/OpenMP a uno, `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`,
`OMPI_MCA_sharedfp=individual` y `MPLBACKEND=Agg`. Pytest se ejecuta como
coordinador serial; las regresiones MPI lanzan sus propios procesos.

```sh
python -m pytest tests/ -q --tb=short
python3 tools/repo/check_import_boundaries.py
python3 tools/repo/validate_layout.py
uv run --project packages/quant_sweep pytest packages/quant_sweep/tests -q
uv run --project packages/quant_sweep lint-imports
```

La CI separa serial y MPI. El paquete requiere su sustrato privado en una revisión
fijada. Rechazos, concurrencia y recuperación forman parte del contrato; vuelve
a comprobarlos cuando cambia su comportamiento.

Los hooks Git pueden compartir validadores con Claude. Verifica
`core.hooksPath` antes de afirmar que están activos y respeta su ejecución.
`CONSTELLATION_COMMIT_OWNER=native` deja trazado/publicación al coordinador.
Preserva índice y cambios ajenos; publica sólo las rutas declaradas.
