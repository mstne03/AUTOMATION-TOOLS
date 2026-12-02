# Aceptación de la fase 1 de vídeo (T21 · SEO-107) — estado a 2026-11-12

Rama `feat/21-aceptacion` desde `feat/video-fase1-integrada` (4366e03). Sin PR ni fusión a `ds/v1`.
Detalle por pieza: `T21-aceptacion-motor.md`, `T21-fidelidad-rendimiento.md`, `T21-smoke-capturas.md`
y la R2 en `R2-fase1.md`.

## ffmpeg de los renders

Todos los renders usan el ffmpeg LGPL del bundle actual: BtbN `n7.1.5-12 win64-lgpl-7.1`, con el
SHA-256 fijado en `app-ui/scripts/prepare-video-engine.sh` (comprobado) y sin `libx264` ni `--enable-gpl`.
Se pasa por `FFMPEG_DIR`; el del PATH (full build de WinGet) no se usa. El build LGPL propio
(W1.5) aún no sustituye a BtbN en estos renders.

**W3.2 (2026-11-19), parte de código cerrada:** el SHA-256 del build propio que da CI
([ejecución 44585754745](https://github.com/mstne03/AUTOMATION-TOOLS/actions/runs/44585754745), a y b
idénticos) coincide con la construcción de testigo de Marc
(`ffmpeg.exe` `f8a83b58…6d85`, `ffprobe.exe` `d22d908e…e01`). **2026-11-21:** en `prepare-video-engine.sh`
lo sustituye la reconstrucción local con `mjpeg` y `settb` (`7a3eb8ed…e24e`, `4f71455e…b28b`, #42), sin la
que ningún clip de usuario renderizaba. **2026-11-22:** la sustituye la que añade el audio de HyperFrames
(`46771c06…748d`, `e367eb8d…30e4`), sin la que ningún vídeo con voz o música renderizaba. **2026-12-02:** CI lo
confirma ([ejecución 46892764752](https://github.com/mstne03/AUTOMATION-TOOLS/actions/runs/46892764752) de
`ffmpeg-lgpl.yml` sobre `feat/21-aceptacion`): a y b idénticos, los mismos SHA-256 que fija
`prepare-video-engine.sh`, y `empaquetar` OK con `REPO_FUENTE` = `mstne03/AUTOMATION-TOOLS` (avisos y tarball del
código fuente). `release.yml` lo toma de la release
`ffmpeg-lgpl-<rev>` (`vars.FFMPEG_LGPL_TAG`) con `FFMPEG_LGPL_DIR`, y el script rechaza `libmp3lame` en el
ffmpeg y en el `dist/` empaquetados. Queda: prueba de Marc de `h264_nvenc` y `h264_mf` con ese build en un
render real, y publicar la release desde `main` (solo se puede tras el merge a `main`) y crear `FFMPEG_LGPL_TAG`.

## Resultados (máquina de Marc)

| Suite | Resultado |
|---|---|
| `cargo test` (con los marcadores de empaquetado de CI) | 14 OK |
| `pytest -q` | 627 OK, 9 omitidos |
| `pnpm test` | 389 OK |
| `npm test` | 1150 OK, 69 omitidos |
| `render:mock` | 1 OK |
| `render:sandbox` | 21 OK |
| `render:aceptacion` (`aceptacion` + `fidelidad-preview`) | CA1, CA5, CA7, CA8: 11 OK (cocina empieza ya por `cartel`); CA4: 10 OK con la métrica nueva (ver «Arreglos tras la R2») |
| `render-real` (`VIDEO_E2E_REAL=1`) | 7 OK, 2 omitidos, 1 falla: el oráculo de sockets (ver abajo) |
| `rendimiento_180s` sin carga (90 escenas, 179 s) | OK: montar 5,2 s / 120 s; `check` 144 s / 600 s; seek máx. 266 ms / 2 s |
| `pnpm e2e` completo | 212 OK (6,7 min) |
| CI (`workflow_dispatch` sobre la rama) | Verde tras trocear la clave centinela de CA7 (`gitleaks` la tomaba por `generic-api-key`) |

**Correcciones de test hechas en la rama:**

- `render-real.test.ts` generaba `voz.mp3` con AAC/ADTS dentro. Desde SEO-110 el motor fuerza el
  demuxer por extensión (`argsEntrada`) y lo rechaza, que es lo correcto. Ahora el fixture es un MP3 de
  verdad (`libmp3lame`, como `e2e-mock`).
- La clave centinela falsa de CA7 se monta troceada, y `.gitleaks.toml` acota el commit 920c1a6 (regla,
  fichero y commit).

**Oráculo de sockets de `render-real` (fila 14 de la tabla negativa):** en esta máquina,
`Get-NetTCPConnection` y `netstat` solo ven 6 sockets en escucha en todo el sistema, y no ven ni un
servidor de prueba en 127.0.0.1, ni dentro ni fuera del sandbox de la sesión. El test lo detecta y
falla cerrado, como debe («la tabla de escuchas no es fiable en este entorno»). La fila queda cubierta
por `render:sandbox` (21 OK) y por la medida manual M-5.

## Arreglos tras la R2 (2026-11-12, con el sí de Marc)

| Punto | Arreglo | Prueba |
|---|---|---|
| R2-1 · bandeja en dos rutas | `carpetaBandeja` = `dirname(VIDEO_ROOT)/bandeja` = `<estado>ideoandeja`, la que escribe `lib.rs` | `recursos.test.ts` (contrato) y `test_bandeja_del_motor_es_la_de_rust` (backend) |
| R2-2 · aviso «undefined» | La preview traduce el `codigo` con la tabla cerrada de `render/resultado.ts` (`aFrase`); el tipo `AvisoPreview` refleja el contrato real (`{ codigo, puertos? }`) | `preview.test.tsx` con la forma real de `POST …/preview` y texto hostil |
| Escena 1 `cartel`/`cifra` (`content_overlap`) | Si el bloque 1 es una escena, su contenido entra cuando acaba el gancho (deja ≥ 1 s visible; si no cabe, el gancho se acorta a ≥ 0,9 s) | `composicion.test.ts` (cartel y cifra) y render real del fixture `cocina`, que empieza por `cartel` |
| CA4 · métrica | Preview frente al render **sin pérdida**: PSNR ≥ 36 dB; preview frente al MP4 de `h264_mf`: SSIM ≥ 0,97 | `fidelidad-preview.test.ts` |

**CA4, medidas (dos ejecuciones idénticas):** MP4 SSIM 0,978 en los 5 instantes; render sin pérdida
PSNR 46,0 / 38,4 / 45,8 / 38,8 / 45,8 dB a 2 / 5 / 8 / 11 / 14 s. Propuse 40 dB con una sola medida
(48,8 dB) y los carteles con el halo radial a pantalla completa dan 38,4–38,8 dB. La diferencia ×10 son
anillos de cuantización del degradado y el antialias del texto, sin bordes dobles: no hay desfase de
fotograma. Umbral calibrado a 36 dB (≈ 2,5 dB de margen sobre el peor caso).

**Hallazgo menor (no arreglado):** el motor devuelve los avisos de la preview como texto (`plan.avisos`),
y `video_rest.py` solo deja pasar objetos con `codigo`, así que esos avisos de texto no llegan a la UI.
Tampoco pueden pintarse tal cual (regla de producto: texto del motor no confiable). Para una fase
posterior: que el motor emita códigos.

**Pendiente de Marc:**

- ~~Layout del editor a 900×600~~: revisado en la app instalada el 02-12 (ver «QA manual»).
- R2 restante: 2 Low (R2-3 IPC desde el iframe sin prueba; R2-4 WebRTC en la preview) y 3 Info, en `R2-fase1.md`.

## Pruebas negativas mínimas de la spec, sobre la rama integrada

| # | Prueba de la spec | Test(s) principales | Suite | Cobertura |
|---|---|---|---|---|
| 1 | Plantilla hostil (`fetch`, `<img //…>`, `WebSocket`) en render y preview | `csp-integracion.test.ts` «una pieza hostil no llega a la red ni en la preview ni en el render (I2 a)» + controles; `sandbox-render.test.ts` | `npm test` (con `VIDEO_ENGINE_DIR`), `render:sandbox` | Completa (sumideros loopback en vez de 203.0.113.1) |
| 2 | JS en `vendor/` con URL externa | `urls-de-red.test.ts` «mira dentro de vendor…» | `npm test` | Completa |
| 3 | `HYPERFRAMES_BROWSER_PATH` inexistente + `chrome.exe` señuelo | `parche-hyperframes.test.ts` «prueba negativa de la spec…», `proceso-entorno.test.ts` | `npm test` | Completa |
| 4 | Render con `HOME` redirigido | `render-real.test.ts` «…HOME redirigido: no toca las cachés del usuario (I13)» | `render-real` | **Parcial**: no mide conexiones a `registry.npmjs.org` |
| 5 | Espía de la CLI: variables de I13 | `proceso-entorno.test.ts` «toda invocación de la CLI lleva el modo cerrado…» | `npm test` | Completa |
| 6 | Entorno de hijos = lista blanca I5 | `proceso-entorno.test.ts` «entornoHijo solo contiene claves de la lista blanca»; `aceptacion.test.ts`; `test_video.py` | `npm test`, `render:aceptacion`, `pytest` | Completa |
| 7 | `.dll` extra en el CfT | `navegador-manifiesto.test.ts`; `render-real.test.ts` «CfT con una .dll añadida…»; `test_navegador.py` | `npm test`, `render-real`, `pytest` | Completa |
| 8 | Zip con `..\..\x.dll` | `test_navegador.py` `test_zip_con_hash_correcto_y_traversal_rechazado`, `test_extraer_rechaza_traversal_sin_escribir_fuera` | `pytest` | Completa |
| 9 | `.mp4` que es HLS/`concat` | `recursos.test.ts` «mp4_que_es_hls_o_concat…» | `npm test` | Completa (comprueba que ffmpeg no se lanza) |
| 10 | PNG 20000² o clip de 2 h | `recursos.test.ts` «png_20000…», «clip_2h…» | `npm test` | Completa |
| 11 | Color con inyección / fuente fuera de lista | `proyecto.test.ts` «proyecto_en_disco_malo…», `esquema.test.ts`, `perfil.test.ts` | `npm test` | Completa |
| 12 | Alineación hostil (`NaN`, retrocede, 10⁶) | `voz.test.ts` «respuesta hostil: no se guarda nada», `tts.test.ts` | `npm test` | **Parcial**: no comprueba explícitamente que el motor sigue vivo |
| 13 | Junction interna a centinela | `test_video_rest.py` `test_junction_interna_centinela_intacta`; `proyecto.test.ts` | `pytest`, `npm test` | Completa |
| 14 | Sockets de descendientes en 127.0.0.1 | `render-real.test.ts`; `sandbox-render.test.ts` | `render-real`, `render:sandbox` | Completa |
| 15 | `<script>` / `{{…}}` escapados | `composicion.test.ts`, `composicion-n.test.ts` | `npm test` | Completa |
| 16 | Recurso symlink/hardlink/junction | `recursos.test.ts` «enlaces (I6)»; `lib.rs` `rechaza_symlink/hardlink/junction` | `npm test`, `cargo test` | Completa |
| 17 | Zip de CfT con un byte cambiado | `test_navegador.py` `test_zip_con_un_byte_cambiado_no_se_abre` | `pytest` | Completa |
| 18 | Binario de CfT cambiado tras verificar | `navegador-manifiesto.test.ts` «exe con un byte cambiado…»; `test_navegador.py` | `npm test`, `pytest` | Completa |
| 19 | Clave de ElevenLabs ausente | `aceptacion.test.ts` (CA7, sobre render real); `generico.test.ts`; `composicion-sin-secretos.test.ts`; `test_video.py` | `render:aceptacion`, `npm test`, `pytest` | Completa |
| 20 | Timeout sin procesos bajo CfT/ffmpeg | `render-real.test.ts` «render con timeout no deja procesos…»; `proceso-barrido.test.ts` | `render-real`, `npm test` | Completa |
| 21 | Renderer Untrusted | `sandbox-render.test.ts` «renderer Untrusted…» | `render:sandbox` | Completa |

Huecos: la fila 4 no mide conexiones a `registry.npmjs.org` y la fila 12 no comprueba que el motor
siga vivo. Todas las suites de la columna «Suite» se han ejecutado en esta rama; la fila 14 en
`render-real` no es medible en esta máquina (ver arriba).

## Pasos manuales de Marc

- **M2 (hecha, 2026-11-21):** WebGPU en el iframe de WebView2 157 con la RTX 4060 (adaptador `nvidia`/`lovelace`):
  57,7 y 59 fps; seek mediana 46–48 ms, máx. 67 ms; sin deriva; fondo `aurora` correcto en todos los seeks
  tras reproducir entero. Detalle en `video-mcp-server/spikes/INFORME-preview.md` («Medición M2»).
- **M-5:** medir los sockets en escucha con la app real durante un render.
- **Clips H.264:** importar y renderizar clips reales (`h264_mf` y `h264_nvenc`).
- ~~**CA8 sin GPU**~~: hecha en un runner Windows sin GPU (02-12, ver «QA manual»).
- **WebRTC:** en WebView2 y en la preview (heredado T12 Medium, R2-4); decidir el riesgo por escrito.
- **OneDrive:** confirmar que el rechazo de `REPARSE_POINT` (T13 M1) no bloquea a usuarios de OneDrive.
- **IPC desde el iframe:** probar a mano que la preview no llega a `sidecar_info` ni a `abrir_url` (R2-3).

## QA manual del 2026-11-26 (WebView2 158 real, `pnpm tauri dev` manejado por CDP)

| Prueba | Resultado |
|---|---|
| Layout 900×600 | Arreglado en `2eaca69`; `layout_b_900x600` y `timeline_900x600` pasan. **App instalada (02-12)**, build local de `e385647` con área cliente de 900×600: Chat, lista de Vídeo y editor caben; el timeline llega al borde derecho y Música y Subtítulos se alcanzan con su scroll; la preview reproduce. Detalle menor: el spinner de carga de la lista de Vídeo sale descentrado a la derecha. Las píldoras «Pendiente» no se vieron (la voz ya estaba generada). |
| M-4 instancia única | Pasa: la segunda instancia registra «Ya hay otra instancia de SEO Studio abierta.», sale con código 0 y no lanza otro sidecar. Las dos instancias tienen que arrancar con los mismos argumentos de WebView2; si no, la segunda muere al crear el WebView (`0x8007139F`) antes de llegar al mutex. |
| R2-2 aviso de puertos | Visto con el sidecar real (E2E del 22-11 con los cuatro puertos ocupados por la app de Marc): «No hay preview: los puertos 47810 a 47813 están ocupados por otro programa…», sin `undefined`. |
| R2-3 IPC desde el iframe | Pasa con matiz: `window.__TAURI_INTERNALS__` **existe** en el iframe (Tauri lo inyecta en todos los marcos), pero `invoke("sidecar_info")` e `invoke("abrir_url")` no reciben respuesta ni dejan rastro en el log de Tauri; `fetch("http://ipc.localhost/…")` lo bloquea la CSP. La barrera es la comprobación de origen de las capabilities (solo `core:default`, sin `remote`). |
| R2-4 WebRTC y sonda de red | Cerrado (ver «Riesgos residuales aceptados» en la spec). `--force-webrtc-ip-handling-policy` no tiene efecto en WebView2. En el iframe: sin `RTCPeerConnection`, irrecuperable desde un iframe hijo, 0 paquetes. En el documento principal: `fetch`, `<img>` y WebSocket hacia la LAN bloqueados, 0 conexiones TCP; el UDP de STUN sigue saliendo (residual aceptado). |
| M-5 sockets durante un render | Pasa (Rápido, 153 muestras cada 2 s): escuchas solo en loopback (API, preview 47810–47813, servidor de la composición de HyperFrames y, en desarrollo, Vite en `::1:1420`); ninguna de `chrome-headless-shell`. Salidas: el motor a `api.elevenlabs.io` (catálogo `GET /v1/voices` al abrir el diálogo de render, por `/voz/coste`; sin coste) y `app-ui` (Rust) a `kb.mstne.dev`. Ninguna desde la CLI ni desde el navegador del render. |
| Clips H.264 | `h264_nvenc`: renders del 22-11 y del 26-11 de `video001` (con clip). `h264_mf`: la segunda pasada con sus argumentos sobre el mismo vídeo de 115 s con clip, 15 s, 12 Mbit/s, fotogramas correctos. |
| CA8 sin GPU | **Pasa (02-12) en un equipo real sin GPU**: runner `windows-latest` (único adaptador «Microsoft Hyper-V Video»), workflow `aceptacion-sin-gpu.yml` ([ejecución 46897840550](https://github.com/mstne03/AUTOMATION-TOOLS/actions/runs/46897840550)), `render:aceptacion` con `VIDEO_E2E_SIN_GPU_REAL=1` (sin `VIDEO_FORZAR_SIN_GPU` ni stub del sondeo), ffmpeg del instalador verificado por SHA-256: 11/11. El sondeo real da solo `h264_mf`; los dos renders salen en Compatible con `h264_mf` (202 s y 580 s para 13 s de vídeo) y el fondo `aurora` cae al degradado CSS con la reserva visible en el job. Se relanza con la etiqueta `ca8-sin-gpu` en una PR. |
| OneDrive (T13 M1) | **No bloquea** (medido el 29-11 con `abrir_regular` sobre ficheros reales de OneDrive). Windows disfraza los placeholders de Cloud Files ante procesos normales: el handle ve `0x20` en un fichero descargado y `0x400020` (`RECALL_ON_DATA_ACCESS`, sin `REPARSE_POINT`) en uno solo en la nube. PowerShell sí muestra `ReparsePoint` (`0x180420`), y de ahí salió el «bloquea» del 26-11. El filtro solo rechaza symlinks, junctions y carpetas; un fichero solo en la nube se descarga al leerlo (no se ha probado la copia de uno, para no descargar ficheros de Marc). |
| R2-1 importación con Rust real | Pasa (29-11, `pnpm tauri dev` con el motor real, diálogo nativo de Windows): foto y clip de 8 s añadidos a `video001`; un clip de 115 s, rechazado por el límite de 60 s; la bandeja queda vacía en los tres casos, también tras el error. Con la app instalada queda el vistazo de Marc. |
| QA de la PR #27 (29-11) | Sobre `feat/21-aceptacion` (`7bbee11`) más el cierre de OneDrive: `pytest` 642 OK tras corregir `test_real_recurso_en_uso_409`, que escribía la bandeja en la ruta anterior a R2-1 (en CI se salta por falta de ffmpeg); `pnpm test` 401, `cargo test` 15, `npm test` 1168 y `pnpm e2e` 218, todo OK. Instalar la app y el vistazo a 900×600 en ella quedan para Marc (no se ejecuta el instalador desde una sesión de Claude Code). |

## Condiciones para `VIDEO_ENGINE=1` en el piloto local

1. T0 aprobada, W3.x integradas (incluida W3.2: el build LGPL propio sustituye a BtbN con el SHA fijado;
   código hecho y CI confirma el SHA y el empaquetado el 02-12; falta la prueba nvenc/mf de Marc y publicar la
   release con el código fuente desde `main`)
   y W3.5 (borrado del spike: **hecho**, SEO-107).
2. M-4 cerrada, M-5 medida y M2 hecha (M2: **hecha**).
3. R2-1 y R2-2 arreglados (hecho) y la importación probada con la app instalada (Rust real, no E2E simulados).
4. Decisión escrita sobre WebRTC en la preview y sonda de red con la app real.
5. Build instalado a mano por Marc; sin release a `main`.
