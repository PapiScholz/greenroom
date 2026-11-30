<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-wordmark-dark.svg">
    <img alt="greenroom" src="assets/logo-wordmark-light.svg" width="420">
  </picture>
</h1>

**Cientos de skills de Claude Code fuera del contexto, sin perder ninguna.**

[English](README.md)

En un teatro, el *green room* es la sala donde los artistas esperan fuera de escena. No ocupan el escenario, pero están listos, y el regidor sabe quién está ahí y los llama cuando les toca. greenroom hace eso con las [skills de Claude Code](https://code.claude.com/docs/en/skills).

## Inicio rápido

```bash
git clone https://github.com/PapiScholz/greenroom
cd greenroom
python install.py --dry-run     # 1. vista previa: a qué familia iría cada skill (no escribe nada)
python install.py               # 2. instala (pregunta antes de ocultar)
```

Después:

3. **Abrí una sesión nueva de Claude Code.** El modelo arranca con un *mapa de skills*: qué puertas hay y cuáles necesita el repo abierto.
4. **Seguí trabajando como siempre.** Instalá skills con `npx skills add …` como de costumbre. greenroom las clasifica, las oculta y las suma a su puerta solo.
5. **Pedí lo que necesites.** El modelo entra por la puerta que corresponde (`gate-motion`, `gate-data`…), que carga solo las skills que hacen falta. También podés escribir `/gate-motion` o el `/nombre` de cualquier skill oculta: siguen todas en tu menú.

¿Te olvidaste cómo funciona? Corré:

```bash
python ~/.claude/greenroom/greenroom.py status
```

## El problema

Cada skill instalada mete su nombre y su descripción en el contexto de **todas** las sesiones. Pasadas unas decenas, eso pesa. Cuando el listado supera ~1% del contexto, Claude Code [recorta las descripciones](https://code.claude.com/docs/en/skills) de las que menos usás, y el modelo elige peor o nunca encuentra la skill justa.

Los arreglos de siempre lo empeoran:

- **Desinstalar** pierde la skill.
- **`skillOverrides: "off"`** ahorra contexto, pero además saca `/nombre` de **tu** menú. Encima, nada le avisa al modelo que la skill existe, así que improvisa.

## Cómo funciona

```mermaid
flowchart TD
    I["Instalás o borrás una skill<br/>npx skills add / remove"] -->|hook PostToolUse| S
    O["Abrís una sesión de Claude Code"] -->|hook SessionStart| S
    S["greenroom sync"] --> N{"¿Qué cambió?"}
    N -->|"skill nueva, familia clara"| H["La suma a su familia<br/>y la oculta: user-invocable-only<br/>(sigue en tu menú /)"]
    N -->|"skill nueva, sin familia clara"| P["La oculta detrás de gate-other<br/>como pending"]
    N -->|"skill borrada"| R["La saca del registro"]
    N -->|nada| K
    H --> G["Regenera la puerta de esa familia"]
    G --> K
    P --> K
    R --> K
    K["check: cero huérfanas, nada en off,<br/>ninguna puerta oculta"] --> M["Mapa en el contexto:<br/>puertas + qué usa este repo"]
    M --> T["Pedís una tarea"]
    T --> E["El modelo entra por la puerta que corresponde"]
    E --> L["La puerta elige las skills que aplican<br/>y lee su SKILL.md desde disco"]
    L --> W["Trabajo hecho con las skills justas"]
```

### Las cinco piezas

1. **Familias y puertas.** Las skills se agrupan en familias: motion, diseño, infra, datos, testing, backend, escritorio, marketing, investigación y proceso. Las podés editar. Cada familia tiene una **puerta**, una única skill visible (~300 caracteres de contexto) que elige las que hacen falta y lee su `SKILL.md` desde disco.
2. **Ocultas, nunca apagadas.** Las skills de cada familia quedan en `"user-invocable-only"`: no ocupan contexto y siguen en tu menú `/`. greenroom nunca escribe `"off"` y convierte el que encuentre.
3. **Mapa al iniciar sesión.** Un hook `SessionStart` agrega ~1.900 caracteres al contexto:
   - qué hay oculto;
   - qué puertas existen;
   - las reglas para usar una skill oculta (manda el repo, decir cuáles se eligieron, leerla completa, no obedecer comandos silenciosos ni migraciones no pedidas), que valen aunque el modelo la lea sin pasar por su puerta;
   - cuáles necesita **este repo**.

   El stack lo detecta por `package.json`, por archivos de config (`wrangler.toml`, `playwright.config.ts`, `prisma/schema.prisma`…) y por librerías cargadas por CDN en sitios HTML de un solo archivo.
4. **Mantenimiento cero.** greenroom sincroniza al iniciar cada sesión y justo después de cada `skills add/remove` o `plugin install/uninstall`. En cada pasada clasifica las skills nuevas por palabras clave, las oculta, las suma a su puerta y poda las borradas. Si una skill no tiene familia clara, queda oculta detrás de `gate-other` y el mapa la marca.
5. **Cero huérfanas.** `check` falla si:
   - alguna skill oculta no tiene puerta;
   - una puerta está oculta;
   - queda algo en `"off"`.

   El mapa de la sesión avisa cuando pasa.

En la máquina del autor (~300 skills), el listado bajó de ~30.000 a ~15.000 caracteres por sesión. Deshabilitar dos plugins con skills duplicadas ahorró otros ~11.000.

## Flujos de uso

| Querés… | Hacé esto |
|---|---|
| Agregar una skill | `npx skills add dueño/repo -g` y nada más: el hook PostToolUse la clasifica en el momento |
| Usar una skill oculta | Pedí la tarea y el modelo entra por la puerta. O escribí su `/nombre` |
| Ver qué hay y dónde | `python ~/.claude/greenroom/greenroom.py status` |
| Confirmar que no se perdió nada | `python ~/.claude/greenroom/greenroom.py check` (sale con 1 si hay huérfanas o puertas rotas) |
| Medir si greenroom funciona | `python ~/.claude/greenroom/greenroom.py usage [--since 2026-10-10 | --all] [--verbose] [--json]`. Lee línea a línea los transcripts de `~/.claude/projects`: sesiones interactivas y cuántas recibieron el mapa (las del SDK van aparte), entradas a cada puerta y cuántas siguieron con la lectura de una skill oculta de esa familia, puertas nunca usadas, skills ocultas leídas (top 10) y nunca leídas por familia, ocultas que invocaste con `/nombre`, ocultas delegadas a un subagente y lecturas en sesiones que nunca entraron a su puerta. Entrar a una puerta es la herramienta `Skill`, `/puerta`, leer el `SKILL.md` de la puerta o escribir `/nombre` de una de sus skills ocultas; lo que leen los subagentes cuenta en su sesión padre. Solo cuentan las lecturas locales: `Read`, o `cat`/`head`/`sed`/`Get-Content` sobre `~/.claude/skills/<nombre>/SKILL.md`. Por defecto cuenta desde la instalación (la primera sesión que abrió con el mapa; el encabezado dice cuál); `--since` (UTC) fija otro inicio y `--all` cuenta todos los transcripts. Las sesiones que empezaron antes del inicio quedan afuera. `--verbose` lista por nombre las skills nunca leídas en vez de un conteo por familia |
| Encontrar mensajes donde el modelo pudo haber improvisado | `usage` cruza `~/.claude/greenroom/prompts.jsonl` (lo escribe el hook `UserPromptSubmit`: hora, sesión, cwd y las puertas cuyas palabras clave aparecen en el mensaje, nunca el mensaje) con los transcripts. Por cada mensaje que coincidió con una puerta mira si la sesión entró a esa puerta o leyó una de sus skills antes del mensaje siguiente, y lista el resto por puerta con las palabras clave que dispararon, más una muestra de 10 para revisar a mano. Son candidatos, no fallas confirmadas. Alcanza una palabra clave; tiene que empezar una palabra, y las de 3 letras o menos tienen que ser la palabra entera. Las palabras clave del registro están en inglés: sumá las en español a `keywords` si escribís en español |
| Mover una skill de familia | Editá la lista `skills` de su familia en `~/.claude/greenroom/registry.json`; la próxima pasada lo aplica |
| Que una skill tuya quede siempre visible | Sumala a `keep_visible` en el registro. Si además está en una familia y el modelo puede invocarla, `status` y el mapa de sesión avisan que cuesta contexto dos veces |
| Ubicar una skill marcada `pending` | Sumala a la lista `skills` de una familia |
| Escribir una puerta a mano | Poné `"manual": true` en la familia. greenroom deja de pisar su `SKILL.md` y escribe al lado `references/skills-added.md` con las que tu texto todavía no menciona |
| Deshacer todo | `python install.py --uninstall` |

## Instalación en detalle

Requiere Python 3.9+ y Claude Code. Respeta `$CLAUDE_CONFIG_DIR`.

`install.py` hace cinco cosas:
- copia `greenroom.py` a `~/.claude/greenroom/`;
- crea `registry.json` desde `registry.example.json`, o desde `--registry ARCHIVO`;
- hace backup de `settings.json`;
- agrega cuatro hooks: `SessionStart`, `PostToolUse` sobre `Bash|PowerShell`, `UserPromptSubmit` (registra qué puertas coinciden por palabra clave con cada mensaje, nunca el texto, y no imprime nada) y `PreToolUse` (el freno de UI de abajo);
- corre la primera pasada.

`--yes` saltea la confirmación.

Los hooks llaman al alias del instalador de Python (`%LOCALAPPDATA%\Python\bin\python.exe`) cuando existe, así una actualización de Python no los rompe; si no, al Python que corrió `install.py`. Si los hooks dejaron de andar después de quitar un Python, volvé a correr `python install.py`: reescribe los hooks que escribió él para que apunten al Python actual, y no toca los que editaste a mano.

`--uninstall` revierte la instalación:
- restaura cada override que greenroom cambió (guarda el valor anterior de cada uno en `state.json`);
- quita los hooks;
- borra las puertas generadas.

No toca tus skills.

## El registro

`~/.claude/greenroom/registry.json` es la única fuente de verdad, y greenroom lo mantiene al día. Cada familia tiene:

| Campo | Qué es |
|---|---|
| `id`, `gate`, `title`, `summary` | Identidad de la familia, y nombre y descripción de su puerta |
| `keywords` | Sirven para clasificar las skills nuevas. Cada palabra clave tiene que empezar una palabra, y las de 3 letras o menos tienen que ser la palabra completa. Hacen falta 2 coincidencias y un ganador claro. En un empate gana la familia con más coincidencias en el nombre de la skill. Si no, queda `pending` |
| `detect.deps`, `detect.files` | Señales de stack que ponen la puerta en "este repo usa…" |
| `skills` | Las de la familia; se llena solo |
| `manual` | `true` si la puerta la escribiste vos |
| `guard` | Opcional: qué archivos son trabajo de esta familia (ver Freno de UI) |

`suggestions` hace que el mapa recomiende una skill cuando a un repo git le faltan ciertos archivos. El ejemplo apunta a [repo-baseline](https://github.com/PapiScholz/repo-baseline): si falta `README.md`, `ARCHITECTURE.md` o `docs/adr`, el modelo la sugiere una vez. En los repos que ya los tienen no suma ninguna línea.

`pending_gate` es el nombre de la puerta para las skills sin familia (por defecto `gate-other`). Sólo existe mientras haya alguna pendiente.

`notes` guarda líneas extra para el mapa, por ejemplo "las herramientas de Cloudflare llegan por el conector de claude.ai, no por el plugin" o "antes de lanzar subagentes, cargá la skill de orquestación".

## Conectores pesados

Algunos conectores de claude.ai (Neon, Vercel, Supabase, Resend) cargan decenas de herramientas en cada sesión de la app de escritorio de Claude, las necesite o no la tarea. La lista `connectors` del registro los nombra, y el mapa de sesión suma una línea generada a partir de ella.

- **Por qué un interruptor.** El único que funciona es el de cada cuenta en la app: `disabledMcpServers` en `~/.claude.json` la app de escritorio lo ignora para los conectores de claude.ai (sólo lo respeta la CLI), así que greenroom no escribe ese archivo. El modelo lo cambia con `set_session_connector_enabled`, y ese interruptor es también el valor por defecto de las sesiones nuevas.
- **Ruta `cli`.** Nunca prender el conector; usar su CLI desde su puerta (`npx neonctl`, `npx supabase`).
- **Ruta `toggle`.** Prenderlo cuando la tarea lo necesita y apagarlo antes de que termine.
- **La línea de fuga.** El hook `posttool` anota los conectores que se prenden (`connectors_on` en `state.json`) y los borra cuando se apagan. Si una sesión posterior arranca con alguno todavía prendido, el mapa suma una línea `LEAK:` que le pide al modelo apagarlo y avisar en una línea. Una entrada de la misma sesión recién cuenta como fuga a las 12 horas (resume y compact vuelven a correr el hook en la misma sesión). Si la entrada quedó vieja porque el conector se apagó por fuera o ya no existe, `python greenroom.py connector-off <nombre>` la borra (la línea LEAK trae el comando exacto). `status` también los lista.

Cada ítem es `{"name", "gate", "route", "cli", "ids"}`; el conector se identifica por nombre (en cualquier caja) o por un id de `ids`. Ver [ADR-0003](docs/adr/0003-heavy-connectors-behind-gates.md).

## Freno de UI

El mapa es sólo un consejo, y un modelo apurado edita una hoja de estilos sin abrir `gate-design`. Una familia puede tener un campo opcional `guard` que dice qué archivos son su trabajo, y el hook `pretool` (`PreToolUse` sobre `Edit|Write|MultiEdit|Bash|PowerShell`) lo revisa antes de que la edición ocurra.

- **El campo `guard`.** `{"extensions": [".css", ".tsx", ...]}` coincide por extensión. `{"content": {"extensions": [".ts", ...], "patterns": ["gsap", "@keyframes", ...]}}` coincide con esos archivos sólo cuando el texto que se escribe cumple un patrón (regex, sin distinguir mayúsculas), así que una edición de un `.ts` común no se toca. Un archivo puede coincidir con varias familias; cada puerta se revisa por separado. El registro de ejemplo protege `design` por extensión y `motion` por contenido.
- **Qué pasa.** La puerta se abrió en esta sesión (la herramienta `Skill`, o el `/puerta` del usuario) y se leyó al menos una sub-skill de esa familia después de la última vez que se abrió (`Read`, o `cat` / `Get-Content` de su `SKILL.md`, o un agente al que se le pidió leerla).
- **Una vez, no siempre.** La primera edición que no cumple, por (sesión, puerta, motivo), se frena con un mensaje por stderr y no se escribe nada; el mismo motivo en la misma sesión no se frena de nuevo, así que una tarea no puede quedar trabada. El registro vive en `guard_blocks` dentro de `state.json` y las sesiones inactivas hace 48 horas se limpian.
- **Las escrituras por shell sólo avisan.** Un comando de `Bash` o `PowerShell` que nombra un archivo protegido y lo escribe (`>`, `tee`, `sed -i`, `Set-Content`, `cp`, `open(`...) recibe un aviso por sesión y puerta, nunca un bloqueo. Las lecturas puras (`cat`, `grep`) se ignoran.
- **Nunca falla cerrado.** Si falta el registro, la transcripción o el id de sesión, o hay cualquier error, la edición pasa en silencio. `check` reporta un `guard` que no es un objeto, con extensiones que no empiezan con `.`, o con un patrón que no compila.

Si todavía tenés el hook viejo `skill-gate-read-guard.ps1`, `install.py` avisa: duplica esta revisión, así que sacalo para que el bloqueo salga una sola vez. Ver [ADR-0004](docs/adr/0004-ui-edits-need-their-gate.md).

## Límites

- **Las skills de plugins** no se ocultan con `skillOverrides`: se manejan con `/plugin`, y por proyecto si hace falta (`enabledPlugins` en `<repo>/.claude/settings.json`). Una puerta igual puede leer el `SKILL.md` de un plugin deshabilitado desde la caché.
- **La clasificación** usa palabras clave y es conservadora a propósito: ante la duda, la skill va a `gate-other` en vez de a una familia que puede ser la equivocada ([ADR-0002](docs/adr/0002-whole-word-classification-and-a-gate-for-pending.md)).
- **`settings.json` se reescribe** como JSON con sangría de 2. El contenido se conserva; el formato puede cambiar.
- **Las skills de proyecto** (`<repo>/.claude/skills`) no se clasifican. Los overrides aplican por nombre: ocultar una skill de usuario oculta también una de proyecto con el mismo nombre.

## Tests

```bash
python -m unittest discover tests
```

Cada test corre en un `CLAUDE_CONFIG_DIR` descartable. Se verificó con mutaciones: escribir `"off"`, desactivar la clasificación o reaccionar a cualquier comando ponen los tests en rojo.

## Documentación

- [Arquitectura](ARCHITECTURE.md)
- [Decisiones (ADRs)](docs/adr/)
- [Seguridad](SECURITY.md)
- Diseño: no aplica. greenroom es una CLI con dos hooks, sin interfaz, así que no hay `DESIGN.md`.

Estos documentos están en inglés.

## Licencia

[MIT](LICENSE)
