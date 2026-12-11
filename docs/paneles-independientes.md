# Paneles independientes: qué módulos se pueden usar sin el agente (SEO-126)

Investigación del 2026-12-11. Responde a una pregunta: qué partes de SEO Studio tienen sentido como
paneles o herramientas autónomas, usables sin pasar por el flujo del agente. Primer caso: un panel
de transcripción y exportación.

## Resumen

- **La app ya está más atomizada de lo que parece.** Canal, KB y Vídeo son rutas propias que hablan
  con el backend por REST sin pasar por el agente. Publicar y Guiones son las que dependen de él.
- **Transcripción es el mejor primer candidato.** Ya existe como job (`transcribe`, riesgo `read`)
  y la UI ya lo encola sin el agente desde Publicar, pero solo como un paso del asistente: se queda
  con `full_text` y tira los `segments` con tiempos, así que no se puede exportar SRT ni VTT.
  Sacarlo a su propio panel es barato y desbloquea la exportación.
- **Hay que cerrar un hueco del gate antes de dar paneles que escriban.** `POST /jobs` acepta
  `kind: "upload"` desde fuera y ejecuta `youtube_upload_video` (riesgo `write`) **sin pasar por
  `Approvals`**. Hoy la UI no lo usa así, pero el contrato del backend lo permite (ver §4).
- **No se solapa con SEO-107.** Los subtítulos del motor de vídeo salen de la alineación por
  carácter de ElevenLabs (`video-mcp-server/src/alineacion.ts`), no de Whisper. El panel de
  transcripción reutiliza la pila de Whisper que ya existe y no añade una segunda pila de ASR.

**Recomendación:** tres candidatos en este orden: (1) Transcripción y exportación, (2) Analíticas
del canal en solo lectura y (3) Editor de metadatos de vídeos publicados con el gate. Arquitectura:
rutas del mismo `createHashRouter` (sin ventanas nuevas de Tauri) y un módulo `acciones.py` en el
backend que sea la única puerta para ejecutar tools desde la UI, con el gate dentro.

## 1. Inventario de módulos y dependencias reales

Lectura del código en `main` a fecha de hoy (`3b40552`).

| Módulo | UI (ruta) | Backend | ¿Usa el agente? | Riesgo de lo que ejecuta | Estado compartido |
|---|---|---|---|---|---|
| **Transcripción Whisper** | Paso 2 de `/publicar` (`state/publicar.ts` → `client.createJob("transcribe")`) | Job `transcribe` → `youtube_mcp.tools.local_transcribe.transcribe_local`; carril `default` de `jobs.py` | No (la UI encola el job sola) | `read` | Store `usePublicar`; el job vive en `jobs.sqlite` y lo sondea `state/jobs.ts` |
| **Base de conocimiento** | `/kb` (`KbScreen.tsx`) | `GET /kb/estado`, `/kb/buscar`, `/kb/fuentes`, `/kb/privada/*`, `POST /kb/update`, `/kb/rollback` | No | Lecturas; altas y borrados de la base privada por REST con `ConfirmDialog` | React Query |
| **Canal y vídeos** | `/canal` (`CanalScreen.tsx`) | `GET /youtube/channel` (caché de 10 min, `canal.py`), `/youtube/status` | Solo los botones «Analizar» y las sugerencias, que abren el chat | `read` | React Query |
| **Publicación** | `/publicar` (`PublicarScreen.tsx`) | `POST /chat` (conversación «publicar»), `/approvals`, job `upload` | **Sí**: el borrador lo escribe el agente y la subida es una tool `write` con `ApprovalCard` | `write` | Store `usePublicar` + `state/conversations.ts` |
| **Guiones** | `/guiones` (Escribir, Revisar, Diagnosticar) | `POST /chat` por modo; `GET /guiones/retencion` en Diagnosticar | **Sí** (los tres modos) | `read` (retención), lo demás es texto del modelo | `state/guiones.ts` + una conversación por modo |
| **Chat / agente** | `/chat` | `agent.py`, `registry.py`, `approvals.py`, `conversaciones.py` | Es el agente | Todas, con el gate para `write`/`destructive` | `state/conversations.ts` |
| **Motor de vídeo** | `/video`, `/video/:id` | `video.py` (proceso del motor), `video_rest.py`, `preview.py`, `navegador.py`; job interno `video_render` en su carril | No | REST propia; `video_render` es interno (POST /jobs lo rechaza) | `state/editor.ts`, `renderModo.ts` |

Notas que condicionan la separación:

- **Cola de jobs** (`jobs.py`): un worker por carril, estado en SQLite, `GET /jobs` lista los
  últimos 50 con su resultado. Sirve tal cual como historial de un panel. No cancela jobs (lo dice
  `state/publicar.ts`): un panel que ofrezca «Cancelar» necesita trabajo en el backend.
- **Gate** (`approvals.py`): `Approvals` no depende del agente (`create`, `wait`, `resolve`), así
  que se puede reutilizar desde una ruta REST sin tocarlo.
- **Rutas de fichero**: `transcribe_local` solo acepta rutas dentro de `allowed_dirs`
  (`youtube_mcp/utils/paths.py → resolve_allowed`). Un panel hereda esa frontera sin hacer nada.
- **WebView con `core:default`**: guardar un fichero en una ruta que elija el usuario pasa por un
  comando de Rust con diálogo nativo, como ya hace `exportar_mp4` en `src-tauri/src/lib.rs`.

## 2. Matriz de módulos

Escala 1–5. **Separabilidad**: 5 = no depende del agente ni del gate y su estado ya es propio.
**Valor**: lo que gana un usuario que no quiere conversar. **Esfuerzo**: 1 = días sueltos, 5 = semanas.

| Módulo | Separabilidad | Valor | Esfuerzo | Veredicto |
|---|---|---|---|---|
| Transcripción y exportación | **5** (job `read`, sin agente, rutas ya validadas) | **5** (subtítulos para cualquier plataforma, texto para blog o guion, audio limpio) | **2** | **Candidato 1** |
| Analíticas del canal (solo lectura) | **4** (tools `youtube_analytics_*` son `read`; falta una vía REST para llamarlas) | **4** (retención, fuentes de tráfico, top vídeos sin gastar tokens) | **3** | **Candidato 2** |
| Editor de metadatos (título, descripción, etiquetas, miniatura) | **2** (es `write`: tiene que ir por el gate) | **4** (la tarea repetitiva más común en YouTube Studio) | **3** (incluye `acciones.py`, que luego reutilizan todos) | **Candidato 3** |
| Subida manual sin borrador del agente | 2 | 3 (ya existe Publicar; aporta poco quitando el borrador) | 2 tras `acciones.py` | Variante de Publicar, no panel aparte |
| Base de conocimiento | 5 | 2 (ya es un panel) | 0 | **Ya está separado.** Sin trabajo |
| Motor de vídeo | 5 | — | — | **Ya está separado** y es SEO-107. No tocar |
| Diagnóstico de retención sin agente | 3 (`/guiones/retencion` es REST; la explicación es del modelo) | 3 | 2 | Absorber en el candidato 2 (curva + picos sin texto del modelo) |
| Guiones (escribir, revisar) | 1 (el producto es texto del modelo) | — | — | No separable: es el agente |
| Chat / agente | — | — | — | Es el núcleo; los paneles lo enlazan, no lo sustituyen |

## 3. Candidatos prioritarios y propuesta de UI

Componentes del catálogo `ui/*` y tokens existentes; `data-testid` nuevos en
`app-ui/docs/pantallas.md` en el mismo commit que la pantalla, con su E2E (regla del `CLAUDE.md`).

### 3.1 Transcripción y exportación (`/transcribir`)

**Qué hace.** Elegir un vídeo o audio de las carpetas permitidas, transcribirlo con el Whisper
local y exportar el resultado. Sin clave de Anthropic: funciona aunque el usuario no haya
configurado el agente (hoy `Inicio` manda a Onboarding si falta la clave; esta ruta no debe
exigirla).

**Layout** (marco común, contenido a dos columnas en ≥ 1100 px, una en menos):

```
┌ Transcribir ───────────────────────────────────────────────────────────┐
│ [ Elegir archivo… ]  video137.mp4   Idioma [ Automático ▾ ]  [Transcribir] │
│ ▓▓▓▓▓▓▓▓░░░░ 62 %                                                       │
├──────────────────────────────────────┬─────────────────────────────────┤
│ Segmentos                    [Buscar]│ Exportar                         │
│ 00:00,0  Hola y bienvenidos…          │ ( ) TXT  (•) SRT  ( ) VTT  ( ) JSON │
│ 00:03,4  Hoy vamos a ver…             │ Líneas de máx. [42] caracteres   │
│ …                                     │ [ Guardar como… ]                │
│                                       │ [ Copiar texto ]                 │
│                                       │ ─────────────                    │
│                                       │ Audio: [ Exportar WAV… ]         │
│                                       │ ─────────────                    │
│                                       │ Recientes (de GET /jobs)         │
│                                       │ · video137  hace 2 h   [Abrir]   │
│                                       │ [ Usar en Publicar → ]           │
└──────────────────────────────────────┴─────────────────────────────────┘
```

- Segmentos como texto plano (`<span>`/`Mono`), nunca HTML: la transcripción es entrada no
  confiable (alguien puede dictar una inyección de prompt en el audio).
- «Recientes» lee los jobs `transcribe` ya terminados de `GET /jobs`: historial gratis, sin tabla
  nueva. Se pierde lo que salga de los 50 últimos; si hace falta más, `GET /jobs?kind=` con límite.
- «Usar en Publicar» rellena `usePublicar` (ruta + transcripción) y navega: Publicar deja de
  transcribir por su cuenta si ya hay texto. Así no hay dos implementaciones del paso.
- Edición de segmentos: **fuera de la v1** (YAGNI). Se añade si el uso real lo pide.

**Backend.**
- Formatos en una función pura `transcripcion_a(formato, resultado, max_linea)` (TXT, SRT, VTT,
  JSON) con su test; `GET /transcripciones/{job_id}?formato=srt` devuelve el texto. Solo acepta
  jobs `transcribe` en estado `done`.
- Audio: job nuevo `extract_audio` (carril `default`, riesgo `read` respecto al gate porque solo
  escribe en la carpeta de estado) que decodifica con PyAV, ya instalado vía `faster-whisper`, a
  WAV 16 bit en `STATE_DIR/exportaciones/<job_id>.wav`. Sin dependencias nuevas. MP3 queda fuera
  (exigiría codificador y licencia; WAV basta).
- Guardar en disco: comando de Rust `guardar_texto(nombre_sugerido, contenido)` con diálogo
  nativo, y reutilizar el patrón de `exportar_mp4` (copia por handle, tamaño limitado) para el WAV.

**Seguridad.** Rutas: siguen pasando por `resolve_allowed`. El nombre sugerido del fichero se
sanea (sin separadores ni reservados de Windows). El WAV temporal se borra tras exportarlo o al
arrancar (como `barrer_papeleras`). Nada de esto toca la red ni el gate: es `read` sobre ficheros
del propio usuario y la escritura final la decide él en el diálogo de guardar.

### 3.2 Analíticas del canal (`/canal` ampliado)

**Qué hace.** Pestañas nuevas dentro de Canal: Retención (curva + picos de un vídeo, lo que ya
calcula `/guiones/retencion`), Tráfico, Top vídeos y Demografía, usando las tools
`youtube_analytics_*` (todas `read`). Cada gráfico lleva «Preguntar al agente» que abre el chat con
el contexto, como ya hacen las sugerencias de Canal.

**UI.** `SegmentedControl` de periodo (7/28/90 días) arriba; una tarjeta por gráfico; la cuota que
cuesta cada consulta visible al lado (ya existe `CuotaLista`).

**Backend.** Necesita la vía de lectura de `acciones.py` (§4): `POST /acciones/{tool}` para tools
`read`. Sin endpoints a medida por gráfico.

**Seguridad.** Solo `read`; los datos de YouTube se pintan como texto y números. La cuota se
contabiliza igual que desde el agente (`quota_of`).

### 3.3 Editor de metadatos (`/canal/video/:id`)

**Qué hace.** Desde la lista de vídeos de Canal, abrir uno y editar título, descripción,
etiquetas y miniatura, con las comprobaciones en vivo que ya tiene Publicar
(`publicar/limites.ts`). «Generar propuesta» opcional con el agente; el usuario puede escribir a mano.

**Gate.** «Guardar» no ejecuta: llama a `POST /acciones/youtube_update_video`, el backend crea un
`Approval` y devuelve su id; la UI muestra la misma `ApprovalCard` (con el diff antes/después y la
cuota) y solo al aprobar se ejecuta. Mismo camino que el agente, sin atajos.

**Seguridad.** `youtube_update_video` ya impide vaciar descripción o etiquetas desde el agente; se
mantiene igual desde el panel porque pasa por el mismo `clean_args`. El borrado de vídeos
(`destructive`) **no** entra en este panel.

## 4. Arquitectura recomendada

### 4.1 Frontend: rutas, no ventanas

Cada panel es una ruta más del `createHashRouter` de `App.tsx`, con su store en `state/` y sus
queries en `api/queries.ts`, igual que Canal o KB. La barra lateral gana una sección
«Herramientas» (de momento solo Transcribir; Canal ya está).

Descarto ventanas nuevas de Tauri (`WebviewWindow`) para la v1: cada ventana necesita su capability,
otro arranque del cliente y sincronizar stores entre ventanas, y no aporta nada que una ruta no
dé. Se puede añadir más tarde («Abrir en ventana») sin rehacer nada, porque el panel ya es una ruta.

Ajuste necesario: `Inicio` manda a Onboarding si falta la clave de Anthropic. Las herramientas que
no usan el modelo (Transcribir, KB, Vídeo) deben seguir accesibles sin clave; Onboarding debería
ofrecer «Usar solo las herramientas» (coordinar con SEO-98, que está tocando `OnboardingScreen.tsx`).

### 4.2 Backend: una sola puerta para ejecutar tools desde la UI

Módulo nuevo `app_backend/acciones.py` con `POST /acciones/{tool}`:

1. Busca la tool en el registro (`registry.by_name`); si no existe o está en `EXCLUDED`, 404.
2. Valida y limpia los argumentos con el mismo `ToolSpec.clean_args`.
3. Según `risk_of(tool)`:
   - `read` → ejecuta (o encola si tiene `job_kind`) y devuelve el resultado.
   - `write` / `destructive` → `approvals.create(...)` y devuelve `{approval_id}`; la ejecución
     ocurre al resolverla aprobada. `destructive` exige el `confirm_id` que ya exige `resolve`.
4. Registra la cuota con `quota_of`, como el agente.

Y una corrección que debe ir **antes** que cualquier panel que escriba: `POST /jobs` debe rechazar
los tipos cuyo tool sea `write`/`destructive` (hoy `upload`), igual que ya rechaza `video_render`
por ser interno. El filtro va en la ruta `create_job` de `main.py` (o el agente pasa a encolar con
`interno=True`), porque hoy `agent.py` llama a `jobs.enqueue` sin ese parámetro. La subida sigue
funcionando por el agente, después de su aprobación, y por `/acciones`. Test: `POST /jobs {"kind":"upload"}` → 400.

Por qué así: el gate vive en un único sitio del backend y no depende de que la UI «se porte bien».
Una ruta REST con el token del sidecar es tan alcanzable como la UI (cualquier proceso local que
lea el token), así que la regla «todo write pasa por el gate» se tiene que cumplir en el servidor.

## 5. Encaje con SEO-107 (vídeo con HyperFrames)

- SEO-107 y sus subtareas (SEO-108 a SEO-113) cubren el motor, el editor y el render. Nada de este
  documento toca `video-mcp-server`, `video.py`, `video_rest.py` ni las pantallas de vídeo.
- Los subtítulos del editor salen de ElevenLabs (alineación por carácter), no de Whisper. La idea
  de SEO-107 de «reutilizar el Whisper de youtube-mcp» aplicaría a vídeos grabados por el usuario;
  si se hace, el panel de transcripción le deja lista la pieza (`segments` con tiempos y el
  exportador JSON/SRT), sin una segunda pila de ASR.
- Posible puente futuro, dentro de SEO-107 y no aquí: «Abrir en el editor de vídeo» desde el panel
  de transcripción.

## 6. Sub-issues de implementación (para crear como hijas de SEO-126)

Pendientes de aprobación de Marc; no están creadas en Plane.

| # | Título | Alcance | Depende de | Esfuerzo |
|---|---|---|---|---|
| A | Gate: `POST /jobs` rechaza tipos de tools write/destructive | `main.py`/`jobs.py`; test que `kind: "upload"` da 400 y que el agente sigue subiendo | — | XS |
| B | Backend: exportación de transcripciones (TXT, SRT, VTT, JSON) | Función pura + `GET /transcripciones/{job_id}`; tests de formato (cortes de línea, tiempos `00:00:03,400` / `00:00:03.400`, vacío) | — | S |
| C | Backend: job `extract_audio` a WAV | Runner con PyAV, carril `default`, limpieza del temporal, test con un fichero corto | — | S |
| D | Tauri: `guardar_texto` y exportación del WAV | Comando Rust con diálogo nativo, nombre saneado, límite de tamaño; reutilizar el patrón de `exportar_mp4` | — | S |
| E | UI: panel `/transcribir` | Pantalla, store, sección «Herramientas» en la barra, `data-testid` en `pantallas.md` y E2E (estados: vacío, transcribiendo, hecho, sin voz, error) | B, C, D | M |
| F | Publicar reutiliza la transcripción del panel | «Usar en Publicar» y Publicar sin re-transcribir si ya hay texto | E | XS |
| G | Acceso a las herramientas sin clave de Anthropic | `Inicio`/Onboarding: «Usar solo las herramientas» (coordinar con SEO-98) | E | S |
| H | Backend: `acciones.py` con el gate | `POST /acciones/{tool}`, read directo, write/destructive por `Approvals`, cuota; tests de los tres riesgos y de tool desconocida/excluida | A | M |
| I | UI: analíticas en Canal | Pestañas Retención/Tráfico/Top/Demografía sobre `/acciones`, con cuota visible y «Preguntar al agente»; contrato y E2E | H | M |
| J | UI: editor de metadatos con aprobación | `/canal/video/:id`, `ApprovalCard` con diff, límites de `publicar/limites.ts`; contrato y E2E | H | M |

Orden propuesto: A (ya, independiente) → B, C, D en paralelo → E → F y G; después H → I y J.

## 7. Fuera de alcance

- Cancelar jobs en curso (la cola no lo soporta; issue aparte si los paneles lo piden).
- Ventanas independientes de Tauri.
- Editar segmentos de la transcripción, exportar MP3 o traducir.
- Cualquier panel que borre vídeos de YouTube.
