# app-ui

Interfaz de escritorio del producto: **Tauri 2** (shell nativo, Rust mínimo) + **React 19 +
TypeScript + Vite**, con TanStack Query para las llamadas y un stream SSE para el chat.
Habla con el sidecar `app-backend` por HTTP en `127.0.0.1:<puerto aleatorio>` con un token
por arranque.

## Requisitos

- Node 22 + pnpm 9.
- Rust (`winget install Rustlang.Rustup`) y Visual Studio Build Tools 2022 con la carga
  "Desarrollo de escritorio con C++" (`Microsoft.VisualStudio.Workload.VCTools`). WebView2 ya
  viene con Windows 11.
- `uv` y el venv de `app-backend` sincronizado (`uv sync --extra dev` en `../app-backend`).

## Arrancar

```bash
pnpm install
mkdir -p src-tauri/binaries/video-engine   # recurso de tauri.conf.json: sin la carpeta, tauri dev no arranca en un clon limpio
pnpm tauri dev
```

Lánzalo desde **Git Bash**, no desde PowerShell: con el shim `pnpm.ps1` la CLI de Tauri
intenta reinstalar dependencias y deja `node_modules` a medias (`ERR_PNPM_PACKAGE_MANAGER_REMOVE_MODULES_DIR`).

Lo que hace el shell Rust (`src-tauri/src/lib.rs`):

1. Genera un token aleatorio de 32 bytes.
2. Lanza `uv run app-backend` con `cwd=../app-backend` y `APP_BACKEND_TOKEN=<token>`
   (`tauri-plugin-shell` desde Rust; el WebView **no** tiene permiso de shell).
3. Lee la primera línea de stdout `{"port": N, "token": "..."}` y la guarda en memoria. Esa
   línea no se registra en ningún sitio; el resto de la salida del sidecar va a stderr con
   prefijo `[sidecar]`.
4. Expone `{port, token}` a la UI con el comando `sidecar_info` (espera hasta 60 s).
5. Ata el hijo a un **Job Object** con `KILL_ON_JOB_CLOSE` (`win32job`): el handle del job
   vive en el estado de la app y el kernel lo cierra cuando el proceso muere de cualquier
   forma (crash, `taskkill /F`), matando al sidecar. Solo el sidecar entra en el job, no la
   app: así el instalador que lanza el updater antes de salir no muere con ella. Además
   `RunEvent::Exit` hace `kill()` explícito en el cierre normal.

En **release** (`cargo build --release` / `pnpm tauri build`) el paso 2 cambia: en vez de
`uv run` lanza `app.shell().sidecar("app-backend")`, el binario de PyInstaller empaquetado
como `externalBin`, con `current_dir` en el directorio de recursos (en Windows, el de
instalación: ahí van `app-backend.exe` y su `_internal/`).

### Sin Tauri (solo navegador)

Para desarrollar la UI o para los E2E, la app también corre en un navegador normal. Fuera de
Tauri lee el sidecar de variables de desarrollo (nunca en producción):

```bash
# en app-backend: APP_BACKEND_TOKEN=mi-token uv run app-backend  → anota el puerto
# en app-ui: crea .env.local (ignorado por git)
VITE_SIDECAR_PORT=12345
VITE_SIDECAR_TOKEN=mi-token
pnpm dev
```

El sidecar solo admite CORS desde `http://tauri.localhost`, `https://tauri.localhost` y
`http://localhost:1420`, así que Vite debe ir en el 1420.

## Estructura

| Ruta | Qué es |
|---|---|
| `src/sidecar.ts` | Obtiene `{port, token}`: `invoke("sidecar_info")` en Tauri, `VITE_*` fuera. |
| `src/api/types.ts` | Contrato del sidecar a mano (eventos SSE, aprobaciones, jobs, ajustes…). |
| `src/api/client.ts` | Cliente HTTP tipado; `chat()` es un `AsyncGenerator<ChatEvent>`. |
| `src/api/sse.ts` | Parser `text/event-stream` sobre `fetch` (EventSource no admite `Authorization`). |
| `src/chat/turno.ts` | Reducer puro que reconstruye un turno a partir de los eventos; `costeUsd`. |
| `src/chat/useChat.ts` | Hook: mensajes, envío, aprobaciones, sondeo de progreso de jobs. |
| `src/chat/*.tsx` | Pantalla de chat, bloque de tool, tarjeta de aprobación, Markdown seguro. |
| `src/screens/*.tsx` | Ajustes, Onboarding, Publicar, Panel de canal, Base de conocimiento. |
| `tokens/` | Fuente de verdad del diseño (`tokens.json`) y su generador (`build.mjs`). |
| `src/styles/` | `tokens.css` (generado, se commitea) y `base.css` (fuentes, reset, foco). |
| `src/ui/` | Componentes del sistema de diseño (CSS Modules sobre tokens). |
| `src/shell/`, `src/state/` | Marco con barra lateral y paleta (Ctrl K); estado global con zustand. |
| `docs/pantallas.md` | **Contrato de layout y estados** que exigen los E2E (no hay Figma). |
| `e2e/` | Playwright: sidecar real en modo `file` + Anthropic falso (`anthropic-mock.ts`). |

## Sistema de diseño

- **Tokens**: `tokens/tokens.json` (colores claro/oscuro, tipografía, espaciado, radios, tamaños)
  es la fuente de verdad. `pnpm tokens` ejecuta Style Dictionary y regenera
  `src/styles/tokens.css` (que se commitea). No edites `tokens.css` a mano.
- **Reglas**: fuera de `tokens.css` no hay colores hexadecimales ni `px` de espaciado
  (`margin`, `padding`, `gap`); `pnpm lint` (stylelint) lo comprueba.
- **Catálogo**: con `pnpm dev`, abre `http://localhost:1420/#/catalogo` para ver todos los
  componentes de `src/ui` en claro y oscuro. La ruta solo existe en desarrollo.
- **Fuentes**: Inter y JetBrains Mono van empaquetadas (`@fontsource`); la CSP solo admite
  `font-src 'self'`.
- **Tema**: Sistema / Claro / Oscuro desde Ajustes; se aplica como `data-theme` en `<html>`.

## Instalador (`pnpm tauri build`)

```bash
# 1. Sidecar (en ../app-backend; ver su README): fetch_model.py + pyinstaller + smoke_test.py
# 2. Copiarlo a src-tauri/binaries con el nombre que exige Tauri (sufijo del target triple):
bash scripts/prepare-sidecar.sh
# 3. Motor de vídeo: src-tauri/binaries/video-engine/ TIENE que existir (es un recurso de
#    tauri.conf.json; sin la carpeta, `tauri build` falla). Una de las dos:
mkdir -p src-tauri/binaries/video-engine && echo "Módulo de vídeo no incluido." > src-tauri/binaries/video-engine/.vacio   # sin motor (lo normal)
bash scripts/prepare-video-engine.sh   # con motor (descarga Node y ffmpeg LGPL; el navegador no va en el instalador)
# 4. Instalador NSIS firmado para el updater (clave fuera del repo):
TAURI_SIGNING_PRIVATE_KEY="$(cat ~/.tauri/seo-studio.key)" TAURI_SIGNING_PRIVATE_KEY_PASSWORD="" pnpm tauri build
# -> src-tauri/target/release/bundle/nsis/SEO Studio_<v>_x64-setup.exe (+ .exe.sig)
```

`tauri.conf.json`: `bundle.targets = ["nsis"]`, `externalBin = ["binaries/app-backend"]`
(el fichero real es `binaries/app-backend-x86_64-pc-windows-msvc.exe`; Tauri le quita el
sufijo al instalar) y `resources = {"binaries/_internal/": "_internal/", "binaries/video-engine/": "video-engine/"}`. Instalación por
usuario (`installMode: currentUser`, sin UAC) en `%LOCALAPPDATA%\SEO Studio`.
Compresor NSIS `zlib` (`bundle.windows.nsis.compression`): con el LZMA por defecto `makensis`
pasó de 45 minutos sin terminar sobre los ~900 MB del sidecar; con zlib tarda ~7 minutos y el
instalador sale de 414 MB. Para instalar en silencio: `SEO Studio_x_x64-setup.exe /S` (desde
Git Bash con `MSYS_NO_PATHCONV=1`, o convierte `/S` en una ruta). `prepare-sidecar.sh` borra la copia anterior de `binaries/` y de `target/release` y
muestra el SHA-256 del `.exe`, para que ningún instalador arrastre un sidecar viejo
(pitfall conocido de NSIS); el workflow de CI compara ese hash con el del bundle.

### Motor de vídeo (opt-in: `VIDEO_ENGINE`)

`scripts/prepare-video-engine.sh` (Git Bash, desde `app-ui/`) compila `video-mcp-server`, instala sus
dependencias de producción sin scripts y baja Node y un ffmpeg LGPL con versión y SHA-256 fijados; lo
deja en `src-tauri/binaries/video-engine/` (layout en la cabecera del script) y Tauri lo copia a
`<instalación>\video-engine`. Aborta si un hash no coincide, si el ffmpeg es GPL o si el bundle lleva
un navegador (I12).

**Navegador del render (SEO-108).** El instalador **no** lleva Chrome. El backend descarga
`chrome-headless-shell` de Chrome for Testing **156.0.8078.73** (~120 MB, 282 MB extraído) cuando el
usuario lo pide (`POST /video/navegador/descarga`; estado y progreso en `GET /video/navegador`), nunca
el modelo, a una ruta fija: `%LOCALAPPDATA%\seo-studio\video\navegador\156.0.8078.73\`. URL, SHA-256,
tamaño, topes y el hash del manifiesto están en `app-backend/app_backend/config.py` (`NAVEGADOR_*`), sin
override por entorno. El motor recibe siempre esa ruta y su `MANIFIESTO-SHA256.json` y nunca busca otro
navegador; en la app instalada, sin el navegador descargado el motor no arranca («Descarga el navegador
del render…») hasta que W1.6b lo relaje al integrar W1.3 + W1.6. En desarrollo, sin red, se instala desde un zip local por el mismo
camino y con el mismo hash: `cd app-backend && uv run python -m app_backend.navegador --zip RUTA`.
Subir de versión = cambiar versión, URL, SHA-256, tamaño, topes y `NAVEGADOR_MANIFIESTO_SHA256` en
`config.py`, repitiendo la comparación de `video-mcp-server/spikes/INFORME-chromium.md`. Una
instalación antigua puede conservar `video-engine/browser/` tras actualizar: ya no se usa.

**Apagado por defecto.** El workflow de release solo empaqueta el motor con la variable de repositorio
`VIDEO_ENGINE=1` (Settings → Secrets and variables → Actions → Variables). Sin ella crea
`video-engine/` con un marcador `.vacio`, el smoke test comprueba que `GET /video/capacidades` da 503
(«módulo de vídeo no instalado») y la verificación final exige que el bundle **no** lleve `node/`. Con
ella, el smoke test descarga de verdad el navegador (`--cft-descargar`) y la verificación exige que el
bundle no lleve `browser/`. Se queda apagada hasta resolver los bloqueantes de
`video-mcp-server/LICENCIAS.md` (obligaciones LGPL de ffmpeg), hasta que haya UI y
hasta que el parche de HyperFrames de W1.3 vaya en el bundle (W2.8) y la comprobación del manifiesto
del motor (W1.6) esté integrada.

**Sin firma de código** (decisión de la Fase 4; un certificado EV/OV cuesta 200-400 EUR al año y
no se compra sin decidirlo). Consecuencia: la primera vez SmartScreen muestra "Windows
protegió su PC"; hay que pulsar *Más información* y luego *Ejecutar de todas formas*. Hay que
decírselo al usuario en la página de descarga. La integridad la garantiza la firma minisign del
updater (la que la app verifica), no SmartScreen.

### Updater

`tauri-plugin-updater` con clave minisign propia (**no** es la del snapshot de la KB):

- Clave privada en `C:\Users\Marc\.tauri\seo-studio.key` (generada con
  `pnpm tauri signer generate --ci`, sin contraseña; **fuera del repo**, y en CI como secreto
  `TAURI_SIGNING_PRIVATE_KEY`; no crees `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`: GitHub no admite
  secretos vacíos y sin él la expresión vale "", que es lo que toca para una clave sin contraseña). Si se pierde, los clientes ya instalados no podrán
  actualizarse nunca: guárdala en el gestor de contraseñas. La pública está en
  `tauri.conf.json > plugins.updater.pubkey`.
- Endpoint `https://kb.mstne.dev/app/latest.json` (Nginx del VPS; `kb-seo/deploy`). El
  cliente compara `version` con la suya, descarga el `-setup.exe` que diga `url`, verifica
  la firma de `signature` con la clave pública embebida y lo ejecuta en modo pasivo; el
  instalador reinicia la app.
- Todo corre en Rust (`update_check`, `update_install` en `lib.rs`): el WebView sigue con
  `core:default` únicamente. La UI (`UpdateBanner`) comprueba una vez al arrancar, avisa y
  solo instala tras `confirm()`. Si no hay red o falta `latest.json`, no muestra nada.

### Publicar una versión

1. Subir `version` en `tauri.conf.json` y `Cargo.toml`; commit; `git tag vX.Y.Z; git push --tags`.
2. `.github/workflows/release.yml`, en dos jobs. `windows` (windows-latest, sin la clave y con
   token de solo lectura): tests del sidecar, modelo, PyInstaller, motor de vídeo solo con
   `VIDEO_ENGINE=1` (si no, el marcador), smoke test, `prepare-sidecar.sh`, tests de la UI,
   `tauri build` sin firma y comprobación del hash del sidecar. `firma` (ubuntu, environment
   `release`, aprobación manual): firma el `-setup.exe` con la CLI de Tauri fijada en
   `.github/firma`, genera `latest.json`, lo verifica con la `pubkey` de `tauri.conf.json` y crea
   la release **en borrador** con `-setup.exe`, `.sig` y `latest.json`.
3. Aprobar el job `firma` (Actions), revisar y publicar el borrador en GitHub.
4. En el VPS: `GITHUB_REPO=owner/repo bash ~/kb-seo/app/deploy/publish-app.sh vX.Y.Z`
   (descarga los tres ficheros, reescribe las URL de `latest.json` hacia `kb.mstne.dev/app/`
   y los deja en `/var/www/app` de forma atómica). El VPS no tiene ninguna clave: CI firma,
   los clientes verifican.

### Verificado el 2026-10-11

Instalador local de 414 MB instalado en silencio (34 s) en `%LOCALAPPDATA%\SEO Studio`
(917 MB en disco); el SHA-256 de `app-backend.exe` instalado coincide con `dist/` y con
`target/release`. La app arranca, el sidecar congelado escucha en `127.0.0.1:<puerto>` y la UI
entra en Chat (clave y `client_secret` leídos del Credential Manager real). `Stop-Process -Force`
de `app-ui.exe` mata también `app-backend.exe` (Job Object), igual que `taskkill /F` en
`tauri dev` mata `uv.exe` y `python.exe`. Reinstalación sobre la versión instalada: 27 s, mismo
hash. El flujo real de publicación (subida/borrado en YouTube) no se repitió en esta sesión.

## Seguridad

- El token vive en memoria de Rust y del WebView; no se escribe en disco ni en logs.
- CSP (`src-tauri/tauri.conf.json`): `connect-src` solo `ipc:` y `http://127.0.0.1:*`; sin
  scripts externos. `capabilities/default.json` solo concede `core:default`. El updater, el
  sidecar y el diálogo "Elegir vídeo…" (`elegir_video`, `tauri-plugin-dialog`) se manejan
  desde Rust: el WebView no recibe permisos de ningún plugin.
- **Riesgo residual aceptado (SEO-136): `connect-src http://127.0.0.1:*`.** El puerto del
  sidecar es efímero y solo se conoce tras arrancarlo, pero la CSP se fija al construir la
  app, antes de `setup`. Un XSS en el WebView podría así hablar con cualquier servicio de
  loopback sin autenticación (Ollama, LM Studio). Tauri 2 permite cambiar la CSP en tiempo
  de ejecución (`context.config_mut()` antes de `build`), pero exigiría reservar el puerto
  en Rust y pasárselo al sidecar (TOCTOU, fallo si está ocupado) o rediseñar el arranque,
  además de tocar el contrato del sidecar y los E2E, a cambio de cubrir un escenario que hoy
  no tiene vector. Mitigaciones vigentes: no hay ningún sumidero HTML (`innerHTML`,
  `dangerouslySetInnerHTML`); la salida del modelo nunca se pinta como HTML; `script-src`
  cae en `default-src 'self'` (sin scripts en línea ni externos); el WebView solo tiene
  `core:default`; el sidecar exige token en cada petición. Reabrir si aparece un sumidero
  HTML o si la UI carga contenido de terceros.
- La clave de Anthropic se envía una vez con `PUT /settings` y la API nunca la devuelve;
  los campos de clave son `type=password` y se vacían tras guardar.
- La salida del modelo es entrada no confiable: el Markdown se renderiza como elementos
  React (sin `innerHTML`), toda escritura pasa por la tarjeta de aprobación y las
  destructivas exigen teclear el `video_id` exacto.

## Tests

```bash
pnpm test        # vitest: parser SSE, cliente, reducer de turno, hook, Markdown
pnpm e2e         # Playwright contra el sidecar real (cierra antes tauri dev / pnpm dev)
pnpm typecheck
pnpm lint         # stylelint: sin hex ni px de espaciado fuera de tokens.css
pnpm tokens      # regenera src/styles/tokens.css desde tokens/tokens.json
```

`e2e/visual.spec.ts` compara capturas de cada pantalla y del catálogo (claro y oscuro, 1200×800
y 900×600) con las de `e2e/__capturas__/`. Tras un cambio de diseño intencionado, regenéralas con
`pnpm e2e visual --update-snapshots` y revisa el diff de las imágenes antes de commitear.

Los E2E arrancan en `globalSetup` un sidecar con `APP_BACKEND_SECRETS=file` en un
directorio temporal, un Anthropic falso (`ANTHROPIC_BASE_URL`) con guiones elegidos por una
marca en el mensaje (`E2E-TEXTO`, `E2E-RECHAZO`, `E2E-BORRAR`) y Vite en el 1420. El setup
aborta si el 1420 ya está ocupado: de lo contrario los tests hablarían con otro sidecar,
quizá el real con credenciales de verdad.

## E2E real (2026-10-11)

Con el sidecar real (Credential Manager, canal Candisito, `claude-opus-5-5`), desde el chat:
rechazo de la propuesta de subida (el modelo lo recibe como resultado normal; 13.861 tokens de
caché por turno), aprobación con subida real por la cola de jobs mostrando la ruta resuelta
`C:\Users\Marc\Videos\demo cs finance.mp4`, y borrado destructivo con confirmación del ID
(botón bloqueado con un ID incorrecto). Coste del flujo completo: ≈ $0,15.
