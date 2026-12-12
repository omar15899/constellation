# Constellation, Git y revisión de agentes

**Decisión de arquitectura · 12 de diciembre de 2026**

Mantener una fuente común para roles, habilidades, criterios de revisión y
diagnóstico. Cada repositorio conserva su índice, rama, validadores y permisos.
El cliente local coordina la tarea. La publicación que exige evidencias queda
disponible para los trabajos que necesitan esa garantía.

La decisión responde a tres objetivos medibles. Una avería en un registro privado
debe afectar solo al trabajo que depende de él. Una publicación debe conservar
los cambios de terceros y llegar al destino autorizado. Una revisión debe
identificar la versión examinada y perder vigencia al cambiar esa versión.

## 1. Qué se pudo reproducir

Se tomó como referencia [la versión `f6eca79`](https://github.com/omar15899/constellation/tree/f6eca79ee9430a8c2b5000f11d50d3f47914fc37).
Los experimentos usan repositorios desechables, nombres de prueba y remotos
locales sin credenciales. Las observaciones permiten identificar mecanismos
concretos. No permiten atribuir retrospectivamente todos los rechazos de otro
repositorio o de otra sesión al mismo motivo.

| Experimento | Resultado anterior o control | Resultado con el cambio |
| --- | --- | --- |
| Cambiar el identificador de dispositivo de un perfil manteniendo los dos inodos. Dejar un registro privado presente. | [La actualización consultaba las reservas antes de conocer los cambios](https://github.com/omar15899/constellation/blob/f6eca79ee9430a8c2b5000f11d50d3f47914fc37/constellation/git.py#L185-L199). La identidad antigua interrumpía la operación antes de contactar con el remoto. | El estado al día y el avance de un archivo ordinario funcionan. La captura privada sigue exigiendo una identidad válida. |
| Terminar una sesión ajena a ese registro. | [El aviso global abría el registro privado y el fallo producía una petición de continuación](https://github.com/omar15899/constellation/blob/f6eca79ee9430a8c2b5000f11d50d3f47914fc37/constellation/hooks.py#L167-L219). | El aviso consulta solo el registro general. Un error de lectura deja el estado sin verificar y permite terminar. |
| Ejecutar `git push origin tema-f` o mencionar `git push --force` dentro de un mensaje de commit. | [La comprobación anterior buscaba fragmentos de texto](https://github.com/omar15899/constellation/blob/f6eca79ee9430a8c2b5000f11d50d3f47914fc37/constellation/hooks.py#L91-L118). Podía confundirlos con una opción destructiva. | El perfil de usuario prescinde del filtro previo. Los adaptadores que lo conservan distinguen argumentos directos y texto entre comillas. |
| Editar un módulo y ejecutar `git add` en la misma sesión de Codex con `workspace-write`. | Se pudo editar el módulo. La creación de `.git/index.lock` falló con `Operation not permitted` y el archivo de bloqueo estaba ausente. | `doctor` distinguió escritura en el árbol de trabajo y ausencia de escritura en el directorio de Git. Con permisos nativos, el mismo cambio llegó al remoto local, con el índice ajeno intacto. |
| Aprobar una versión con dos revisores encargados. | Una aprobación independiente podía bastar aunque faltase el segundo informe. | Un contrato que incluye los dos identificadores espera ambas aprobaciones sobre la misma huella. Un rechazo vigente impide la publicación. |

El control con Git nativo ya funcionaba antes del cambio. El proyecto había
[separado el uso directo de Git del flujo registrado](https://github.com/omar15899/constellation/commit/1bc31da20e4e38596f2798ab30304de0cf94f136).
Todavía quedaban dependencias en las órdenes auxiliares y en los eventos del
cliente. Un fallo al terminar el turno, un rechazo local al escribir el índice y
una denegación del servidor requieren comprobaciones distintas.

## 2. Cómo localizar el fallo en una sesión

Ejecutar el diagnóstico desde el proceso que experimenta el fallo. Sustituir
la raíz por la del repositorio propietario y la ruta por un archivo concreto.

```sh
python3 -I -B constellation.py doctor /ruta/al/repositorio src/private/api.py
```

| Señal | Interpretación y acción |
| --- | --- |
| `write_access_hint.worktree=true` y `git_dir=false` | El proceso parece poder editar archivos y carecer de acceso al índice. Revisar el modo de la sesión. El [aislamiento de Codex protege directorios especiales](https://learn.chatgpt.com/docs/agent-approvals-security#protected-paths-in-writable-roots). La consulta de permisos es orientativa, sin escrituras de prueba. |
| `index_locked=true` | Existe el archivo de bloqueo. Identificar la operación en marcha y comprobar su estado antes de actuar. El diagnóstico conserva el bloqueo. |
| `ignored_by_git=true` | Una regla de Git excluye el archivo nuevo. Identificarla con `git check-ignore -v -- ruta`. Si ya está en el índice, una regla coincidente tiene [otro efecto](https://git-scm.com/docs/gitignore). |
| `tracked_publication_restriction=ambiguous_name` | En la vía registrada, una carpeta `private` o `sessions` requiere distinguir código y datos. Se puede declarar el archivo de código exacto en `policy.source_paths` si corresponde. |
| `project_pattern`, `protected_component` o `runtime_or_secret` | Revisar el límite del propietario. La excepción de código no anula estas restricciones ni habilita la subida de material privado. |
| `private_capture=unverified_owner` | Verificar por separado el vínculo de la bóveda. Puede haber cambiado el dispositivo, la raíz, el directorio de Git o el recibo. La captura permanece protegida. |
| `upstream.state=local_snapshot` | Las distancias se calculan contra la referencia local de seguimiento. Verificar el SHA remoto en el destino autorizado con `git ls-remote --exit-code REMOTO refs/heads/RAMA`. |
| `remote_access=not_checked` | El diagnóstico local nunca certifica acceso remoto. Ante errores de autenticación, permisos o reglas de rama, comprobar la cuenta que usa el transporte de Git y las [reglas del servidor](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches). |

Un repositorio privado de GitHub puede recibir código autorizado de una cuenta
con acceso. El nombre de una carpeta tampoco determina el contenido de un
archivo. Por ejemplo, `{"source_paths":["src/private/api.py"]}` dentro de
`policy` aclara un nombre ambiguo. Esta lista no hace que Git incluya archivos
ignorados. La adopción de trabajo preparado exige autorización y contenido real
en el índice. `git add -N` por sí solo deja una intención. El clasificador de
rutas no examina secretos ocultos en el contenido de un archivo ordinario.
Las restricciones acompañan al [árbol de trabajo vinculado](https://git-scm.com/docs/git-worktree)
del propietario. Si se cambia la ubicación local de la bóveda, su raíz
canónica sigue protegida junto a la copia registrada.

## 3. Qué conviene centralizar

| Opción | Trabajo local y sin conexión | Revisión y alcance | Coste y principal riesgo |
| --- | --- | --- | --- |
| Git y configuración independientes en cada proyecto | Una avería queda localizada | Cada equipo mantiene sus criterios | Se duplican las instrucciones y pueden divergir |
| Un único repositorio para todos los proyectos | Un índice y un historial compartidos | Una revisión puede cruzar dominios | Migración, permisos y exposición de datos se acoplan. Los propietarios actuales tienen destinos distintos |
| Un intermediario obligatorio para cada comando | Cada operación depende del intermediario | Control local uniforme si todas las herramientas pasan por él | Un fallo de configuración o del registro puede inmovilizar repositorios ajenos |
| **Biblioteca central y eventos nativos por sesión** | **Git y la edición funcionan independientemente del registro** | El coordinador delega. El contrato opcional exige informes vigentes | Hay que verificar qué eventos y herramientas admite cada cliente |
| Revisión en GitHub por evento | El trabajo local continúa | Cubre cambios enviados desde otros clientes y equipos | Requiere activar cada repositorio, decidir permisos y asumir coste remoto. Los cambios locales aún no publicados quedan fuera |

La cuarta opción cubre el trabajo local con varios propietarios y clientes.
La quinta la complementa si se necesita supervisar también cambios hechos
fuera de las sesiones locales. La decisión cambiaría si todos los proyectos
compartieran permisos, ciclo de despliegue e historial, o si la organización
exigiera que ningún cambio pudiera integrarse sin una aprobación del servidor.

```mermaid
flowchart TD
    A[Petición en Codex] --> B[Coordinador y alcance autorizado]
    B --> C[Identificar propietario, rama e índice]
    C --> D[Actualizar si es seguro y procede]
    D --> E[Autores con archivos asignados]
    E --> F[Candidato integrado y comprobaciones]
    F --> G[Revisor independiente y especialistas según el riesgo]
    G -->|Hallazgo| H[Corregir y verificar con otra persona o agente]
    H --> F
    G -->|Entrega local| L[Conservar localmente]
    G -->|Publicación autorizada| I{Flujo elegido}
    I -->|Nativo| J[Git del propietario]
    I -->|Registrado| K[Huella, controles y aprobaciones vigentes]
    K --> J
    J --> M[Verificar el SHA en la rama remota]
```

## 4. Qué se ejecuta y quién decide

El [perfil de usuario de Codex](../README.md#codex-for-one-user) instala tres
[hooks de sesión](https://learn.chatgpt.com/docs/hooks). Cada uno es una orden
local breve. Las instrucciones entran en el contexto del coordinador. El
[cliente despliega los subagentes](https://learn.chatgpt.com/docs/agent-configuration/subagents)
según las instrucciones aplicables, sus permisos y sus herramientas.

1. **Al recibir el encargo**, `UserPromptSubmit` recuerda comprobar la raíz
   y sus instrucciones. Para cambios en línea, el coordinador solicita
   `pull ROOT` una vez por propietario. Una consulta o una entrega local no
   motiva una actualización remota. El comando comprueba rama, trabajo local,
   operaciones en curso y reservas. Ante varias entradas de
   [`branch.<name>.merge`](https://git-scm.com/docs/git-config#Documentation/git-config.txt-branchltnamegtmerge),
   omite la actualización automática. Solo integra por
   [avance rápido](https://git-scm.com/docs/git-pull). Vuelve a comprobar el
   estado después de obtener los objetos. Un archivo de reglas que pueda
   exponer el registro privado requiere inspección.
2. **Tras editar con `apply_patch`**, `PostToolUse` pide agrupar los cambios y
   revisar la versión integrada antes de entregarla. Un cambio de comportamiento
   en un solo archivo ya merece revisión. Los editores externos y las escrituras
   mediante otros comandos no generan este evento específico.
3. **En cada versión estable**, el coordinador proporciona al revisor el
   requisito, archivos, huella y resultados. Un especialista examina permisos,
   privacidad o riesgos de publicación si procede. Un tercer agente verifica
   correcciones materiales que no haya escrito ni descubierto. El papel de
   revisor de solo lectura expresa una tarea. El aislamiento efectivo lo
   determina el cliente. Se respeta una petición expresa de trabajar solo.
4. **Al publicar**, el coordinador verifica el historial saliente completo,
   mantiene intactos los cambios ajenos y comprueba el SHA remoto. El
   [destino de un push](https://git-scm.com/docs/git-push) puede diferir de la
   rama de seguimiento. En publicación automática se exige un destino explícito
   si los nombres de las ramas difieren, hay un remoto de push distinto, existe
   un refspec personalizado o la configuración desactiva el push implícito.
5. **Al terminar el turno**, `Stop` informa de tareas generales asociadas
   que siguen abiertas. No aprueba trabajo, fuerza otro turno ni examina las
   tareas del registro privado. Los tres manejadores evitan conservar el
   contenido de la petición, el parche o la respuesta.

Los [hooks de Git](https://git-scm.com/docs/githooks) cumplen otra función.
`pre-commit` y `pre-push` pueden rechazar la operación. `post-commit` se
ejecuta cuando el commit ya existe. Git no ofrece un `post-push` local
estándar para verificar el destino. Lanzar un push desde cada commit enviaría
también borradores locales. Por eso los hooks de sesión no ejecutan Git por
su cuenta y el instalador respeta los validadores de cada propietario.

### Cuando la revisión debe ser obligatoria

Usar el [contrato de publicación](../README.md#tracking-a-task-and-publishing)
si se necesita impedir que *esa vía* continúe sin evidencia. El siguiente
fragmento ilustra los campos de una publicación autorizada. Los identificadores
de ejemplo deben sustituirse por los que devuelva el cliente.

```json
{
  "root": "/ruta/al/repositorio",
  "mode": "publish",
  "requirement": "Aceptar intervalos contiguos sin alterar la entrada",
  "coordinator": "coordinador-nativo",
  "session_id": "sesion-propietaria",
  "assignments": {"src/intervalos.py": "autor-nativo"},
  "required_checks": ["intervalos"],
  "required_reviewers": ["revisor-funcional", "revisor-publicacion"],
  "remote": "origin",
  "ref": "refs/heads/intervalos",
  "publication_message": "Fusiona los intervalos contiguos"
}
```

En `status`, `gate.fingerprint` identifica el candidato y sus evidencias.
La última decisión de cada revisor para esa huella sustituye a la anterior.
`gate.missing_reviewers` enumera las aprobaciones pendientes. El último
`review` con `verdict` explícito que completa las condiciones dispara la
publicación. Omitir `publication_message` reserva la publicación para una
orden posterior. Omitir `required_reviewers` conserva el contrato histórico
de una aprobación independiente. Los ID son declaraciones locales. Para
exigir una identidad autenticada a todos los colaboradores se necesitan
reglas en el servidor.

`publish` comprueba el historial previo antes de añadir otro commit. Un
commit nativo anterior sin evidencia para ese destino requiere resolver el
historial pendiente. `commit` permite preparar trabajo registrado sin conexión.
Si el servidor aceptó un push y se perdió la respuesta, `publish` o `recover`
reconcilian el SHA ya creado. El índice temporal y el recibo de recuperación
permiten conservar los cambios preparados por otros autores.

## 5. Coste medido y límites de escala

En la [implementación de partida](https://github.com/omar15899/constellation/blob/f6eca79ee9430a8c2b5000f11d50d3f47914fc37/constellation/git.py#L923-L945),
Python materializaba el árbol del destino y el árbol de cada commit saliente.
La versión actual compara **cada commit contra el destino**, con
[`git diff-tree`](https://git-scm.com/docs/git-diff-tree) sin detección de
renombrados y excluyendo las bajas. Git puede omitir subárboles idénticos.
Un cambio de modo, de objeto o de nombre de destino sigue siendo observable.
Si una versión intermedia añade datos privados y otra los borra, la primera
sigue entrando en el análisis. Una referencia nueva carece de base y conserva
el examen completo.

Medianas locales en milisegundos con Python 3.14.6 y Apple Git 2.50.1. Para cada
escenario se usaron los mismos objetos Git en ambas versiones, una ronda de
calentamiento y siete pares de mediciones alternando el orden. Se comprobó la
lista ordenada de SHA en cada ejecución.

| Escenario sintético | Archivos | Commits | Antes | Ahora | Reducción |
| --- | ---: | ---: | ---: | ---: | ---: |
| Un archivo distinto por commit | 100 | 4 | 130,13 | 113,23 | 13,0 % |
| Un archivo distinto por commit | 12.000 | 16 | 527,25 | 288,91 | 45,2 % |
| Todos los archivos en cada commit | 12.000 | 4 | 382,35 | 332,33 | 13,1 % |

Se midió solo `check_outgoing`. El ensayo usa árboles de cien archivos por
directorio y reutiliza blobs sintéticos. Las cachés, la dispersión de las
rutas y la carga de la máquina afectan al tiempo. No mide inferencia, red,
creación del candidato ni la duración total de un push. Tampoco demuestra
que esta arquitectura sea óptima para cualquier organización.

Para reproducir en un entorno POSIX con la revisión base de confianza, desde
la raíz del proyecto y sin conexión a remotos, se puede usar el
[programa de medida](../tests/benchmark_outgoing.py).

```sh
base="$(mktemp -d)"
git archive f6eca79ee9430a8c2b5000f11d50d3f47914fc37 constellation | tar -xf - -C "$base"
python3 -I -B tests/benchmark_outgoing.py "$base"
```

La publicación registrada aún serializa operaciones con el bloqueo del
registro, incluso durante parte del transporte. Las consultas de avisos
leen instantáneas sin esperar ese bloqueo. Antes de particionar el registro
conviene medir espera por propietario y destino, número de tareas y duración
del transporte. Dos copias distintas pueden publicar al mismo destino.
Un bloqueo por directorio local sería insuficiente para coordinarlas.

## 6. Supervisión y operación

La supervisión local permanece disponible en las sesiones compatibles en
las que el cliente admite los hooks. Verificar por separado el descubrimiento
de los ocho roles, las cinco habilidades y los tres eventos, la ejecución
efectiva de una revisión y la aceptación de un SHA por el remoto. Un hook
aceptado no demuestra que un agente haya contestado.

En dos sesiones efímeras de Codex CLI 0.177.3 con permisos nativos se pidió
el mismo cambio de comportamiento en un archivo, con otro archivo ya preparado
en el índice. La primera completó la publicación local sin delegar. Tras
precisar que el criterio incluye cambios de un solo archivo, la repetición
registró dos lanzamientos de agentes, un commit con la ruta prevista y el
mismo SHA en el remoto de prueba. En ambas se preservó el trabajo ajeno.
Estas observaciones permiten comprobar el mecanismo. Una repetición no
estima la frecuencia de delegación ni acredita por sí sola dos dictámenes.

En otra ejecución se usó `src/private/windows.py`, un módulo sintético
ya rastreado por Git. Se solicitaron recuentos de revisión en la respuesta
estructurada. El cliente registró dos lanzamientos y una espera antes del
commit. El coordinador declaró haber recibido los dos informes antes de
crear el commit. Una comprobación independiente del repositorio y del remoto
local confirmó que solo cambió ese archivo y que el contenido preparado
del segundo archivo se mantuvo en el índice.

Para añadir cobertura cuando el cliente esté cerrado, hay dos opciones
complementarias que requieren configuración por propietario.

- **Antes de integrar una propuesta**, la
  [revisión automática de pull requests de Codex](https://learn.chatgpt.com/docs/third-party/github)
  cubre las solicitudes configuradas. Una regla de rama puede exigir los
  controles que el propietario decida. Esta combinación afecta al flujo de
  pushes directos y requiere una decisión propia de cada proyecto.
- **Después de un envío directo**, un flujo autorizado de
  [GitHub Actions activado por push](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#push)
  puede comprobar el SHA sin efectuar nuevas escrituras. La lógica común se
  puede versionar en un [flujo reutilizable](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows).
  Si se elige un servicio de webhooks, se necesita deduplicar por
  [identificador de entrega](https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks)
  y [recuperar entregas fallidas](https://docs.github.com/en/webhooks/testing-and-troubleshooting-webhooks/redelivering-webhooks).

Este perfil local deja ambas opciones remotas sin activar. Tampoco instala
un servicio residente. Para evaluar una ampliación bastan recuentos de cambios
que recibieron revisión, revisiones obsoletas, fallos de destino y discrepancias
de SHA. Se pueden contrastar en una prueba aislada sin registrar mensajes,
parches ni conversaciones.

### Comprobación y retirada

Las pruebas de [Git](../tests/test_git.py), [CLI](../tests/test_cli.py),
[revisión](../tests/test_state.py), [eventos](../tests/test_hooks.py),
[instalación](../tests/test_install.py) e [identidad](../tests/test_vault.py)
cubren los casos reproducidos. El [probe nativo](../tests/probe_native.py)
comprueba un proceso nuevo. El [procedimiento de instalación](../README.md#codex-for-one-user)
separa la instalación y la confianza en los comandos.

Para desactivar la integración, deshabilitar primero sus tres comandos en
`/hooks`. La [reversión por recibo](../README.md#recover-or-roll-back)
preserva modificaciones posteriores, incluidas las decisiones de confianza
que el propio cliente escribe en la configuración. En la instalación canónica
POSIX, el recibo de identidad exige estado privado del usuario y comprueba los
dos inodos originales sobre el volumen actual. No sustituye el registro del
propietario ni modifica su repositorio.
