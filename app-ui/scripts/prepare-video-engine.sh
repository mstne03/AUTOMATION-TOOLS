#!/usr/bin/env bash
# Prepara el motor de vídeo para el instalador en src-tauri/binaries/video-engine (D10), que
# tauri.conf.json copia a <instalación>/video-engine. Layout (el que espera app_backend/video.py):
#
#   video-engine/node/node.exe                Node 22 LTS win-x64 (versión y SHA-256 fijados)
#   video-engine/app/                         dist/, plantilla/, catalogo/, package.json y
#                                             node_modules de producción (npm ci --omit=dev), con
#                                             el parche de HyperFrames aplicado (I3): --ignore-scripts
#                                             no ejecuta el postinstall, así que se aplica a mano.
#   (el navegador del render, Chrome for Testing, no va en el instalador: lo descarga el backend
#    en el primer uso, SEO-108)
#   video-engine/ffmpeg/ffmpeg.exe, ffprobe.exe         ffmpeg LGPL propio (W1.5, SHA-256 fijado), solo esos dos
#   video-engine/LICENSES/                    avisos de cada pieza
#
# Las descargas se cachean en %LOCALAPPDATA%\seo-studio-dev\descargas\<pieza>-<versión>\ (en CI,
# en un directorio temporal). Los archivos descargados son datos no confiables: se comprueba su
# SHA-256 antes de abrirlos y cada uno se extrae en su propia carpeta vacía. Aborta si un hash no
# coincide o si el ffmpeg trae libx264, libopenh264 (o cualquier parte GPL / nonfree).
#
#   bash scripts/prepare-video-engine.sh        # desde app-ui/, en Git Bash
set -euo pipefail
cd "$(dirname "$0")/.."

NODE_VERSION=22.23.4
NODE_ZIP=node-v$NODE_VERSION-win-x64.zip
NODE_URL=https://nodejs.org/dist/v$NODE_VERSION/$NODE_ZIP
NODE_SHA256=cbc74b5e0982c9dbb41525fd8fb5dcd32fbee237863f7829072f4639a1ce5f20
# I9 (SEO-118): además del SHA-256 fijado, SHASUMS256.txt tiene que venir firmado por quien publicó la
# versión, y su línea del zip tiene que ser ese mismo SHA-256. Así un cambio del hash en este script sin
# la firma del releaser no pasa. Ancla de confianza: la clave pública de scripts/claves/, tomada de
# github.com/nodejs/release-keys (keys/<huella>.asc), y la huella, listada en «Release keys» del README
# de nodejs/node. Firmante de v22.23.4: Antoine du Hamel. Al subir de versión, comprobar quién firma
# (gpg --list-packets SHASUMS256.txt.sig) y traer su clave por esa misma vía.
NODE_GPG_HUELLA=5BE8A3F6C8A5C01D106C0AD820B1A390B168D356
NODE_GPG_CLAVE=scripts/claves/node-$NODE_GPG_HUELLA.asc

# ffmpeg LGPL propio (W1.5, video-mcp-server/ffmpeg-build), reproducible: el SHA-256 es el control,
# venga de donde venga el fichero. FFMPEG_LGPL_DIR = carpeta con ffmpeg.exe, ffprobe.exe, LICENSES/ y
# LEEME-FFMPEG.txt (construir.sh + recopilar-avisos.sh, el mismo contenido que la release).
# En release.yml, FFMPEG_LGPL_DIR es la release ffmpeg-lgpl-<rev> descargada (vars.FFMPEG_LGPL_TAG);
# en local, una construcción propia. Mientras esa release no exista, un bundle NO se distribuye: la
# oferta de código fuente de LEEME-FFMPEG.txt apunta a ella. Hashes: los de la construcción local de
# Marc con mjpeg, settb y el audio de HyperFrames (2026-11-22, verificar-binario.sh entero). PENDIENTE: confirmarlos con una
# ejecución de CI de ffmpeg-lgpl.yml (a y b idénticos) antes de cualquier release.
FFMPEG_VERSION=7.1.5
FFMPEG_SHA256=46771c06d373197a44144bb6a58b3cb989a5152a99bbd6af0ad07d06adbc748d
FFPROBE_SHA256=e367eb8d3e9a12c4a55043de48092007f06ddf5fb4f773c2aa855784c30930e4

HYPERFRAMES_VERSION=0.8.206
# I12 (SEO-118): el paquete de npm de puppeteer-core no trae su LICENSE; el texto viene del repositorio en
# la etiqueta puppeteer-core-v<versión>. Si la versión del bundle cambia, el script aborta.
PUPPETEER_CORE_VERSION=25.16.0

MOTOR=../video-mcp-server
DEST=src-tauri/binaries/video-engine
LICENCIAS=scripts/licencias

if [ -n "${CI:-}" ]; then
  DESCARGAS="$(cygpath -u "${RUNNER_TEMP:-${TMPDIR:-/tmp}}")/seo-studio-descargas"
else
  [ -n "${LOCALAPPDATA:-}" ] || { echo "LOCALAPPDATA no está definida (ejecuta desde Git Bash en Windows)." >&2; exit 1; }
  DESCARGAS="$(cygpath -u "$LOCALAPPDATA")/seo-studio-dev/descargas"
fi
TRABAJO=$(mktemp -d)
LISTO=0
# Si el script falla a medias, no queda un DEST parcial que tauri build pudiera empaquetar.
trap 'rm -rf "$TRABAJO"; [ "$LISTO" = 1 ] || rm -rf "$DEST"' EXIT

falla() { echo "ERROR: $*" >&2; exit 1; }

# comprobar_sha FICHERO SHA256: aborta si no coincide.
comprobar_sha() {
  local real
  real=$(sha256sum "$1" | cut -d' ' -f1)
  [ "$real" = "$2" ] || falla "SHA-256 de $1 no coincide: $real (esperado $2). Borra el fichero si es una descarga corrupta."
}

# bajar PIEZA URL FICHERO -> imprime la ruta en la caché, sin verificar (lo hace quien llama).
bajar() {
  local carpeta="$DESCARGAS/$1" f="$DESCARGAS/$1/$3"
  mkdir -p "$carpeta"
  if [ ! -f "$f" ]; then
    echo "Descargando $2" >&2
    curl -fL --proto '=https' --tlsv1.2 --retry 3 -o "$f.part" "$2"
    mv "$f.part" "$f"
  fi
  echo "$f"
}

# descargar PIEZA URL FICHERO SHA256 -> imprime la ruta del fichero verificado.
descargar() {
  local f
  f=$(bajar "$1" "$2" "$3")
  comprobar_sha "$f" "$4"
  echo "$f"
}

# verificar_sumas_node SUMAS FIRMA CLAVE HUELLA FICHERO SHA256 (I9): mismo patrón que verificar_firma de
# video-mcp-server/ffmpeg-build/descargar-fuentes.sh. La clave tiene exactamente una primaria, la de la
# huella; gpg acepta la firma; ni mala, ni caducada, ni revocada; VALIDSIG de esa primaria con
# SHA-256/384/512; y SUMAS lista FICHERO una sola vez, con SHA256.
verificar_sumas_node() {
  local gh estado="" claves primaria algoritmo lineas fallo=""
  command -v gpg >/dev/null || falla "falta gpg (Git Bash lo trae) para verificar la firma de Node (I9)"
  gh=$(mktemp -d)
  if ! GNUPGHOME=$gh gpg --batch --quiet --no-autostart --import "$3" 2>/dev/null; then fallo="clave ilegible ($3)"
  else
    claves=$(GNUPGHOME=$gh gpg --batch --with-colons --list-keys 2>/dev/null | awk -F: '/^pub/ {p = 1; next} p && /^fpr/ {print $10; p = 0}')
    if [ -z "$claves" ] || [ "$(wc -l <<<"$claves")" -ne 1 ]; then fallo="$3 debe tener exactamente una clave primaria"
    elif [ "$claves" != "$4" ]; then fallo="$3 es $claves, no la huella fijada $4"
    elif ! estado=$(GNUPGHOME=$gh gpg --batch --status-fd 1 --verify "$2" "$1" 2>/dev/null); then fallo="gpg rechaza la firma"
    fi
  fi
  GNUPGHOME=$gh gpgconf --kill all 2>/dev/null || true
  rm -rf "$gh"
  [ -z "$fallo" ] || falla "SHASUMS256.txt de Node: $fallo (I9)"
  # gpg sale con 0 aunque la clave esté caducada o revocada: esta línea es la que lo impide.
  ! grep -qE '^\[GNUPG:\] (BADSIG|ERRSIG|EXPSIG|EXPKEYSIG|REVKEYSIG) ' <<<"$estado" \
    || falla "SHASUMS256.txt de Node: firma no válida, caducada o de clave revocada (I9)"
  primaria=$(awk '$2 == "VALIDSIG" {print $NF}' <<<"$estado")
  algoritmo=$(awk '$2 == "VALIDSIG" {print $10}' <<<"$estado")
  [ "$primaria" = "$4" ] || falla "SHASUMS256.txt de Node: firmado por '$primaria', no por $4 (I9)"
  [[ " 8 9 10 " == *" $algoritmo "* ]] || falla "SHASUMS256.txt de Node: resumen $algoritmo (se exige SHA-256/384/512) (I9)"
  lineas=$(tr -d '\r' <"$1" | awk -v f="$5" '$2 == f')
  [ -n "$lineas" ] && [ "$(wc -l <<<"$lineas")" -eq 1 ] || falla "SHASUMS256.txt de Node no lista $5 exactamente una vez (I9)"
  [ "$(cut -d' ' -f1 <<<"$lineas")" = "$6" ] || falla "SHASUMS256.txt firmado dice otro SHA-256 para $5 que el fijado en el script (I9)"
}

# extraer ZIP -> imprime una carpeta nueva y vacía con su contenido.
extraer() {
  local x
  x=$(mktemp -d "$TRABAJO/x.XXXXXX")
  unzip -q "$1" -d "$x"
  echo "$x"
}

# parchear_hyperframes: el sandbox y el cierre de red viven en el parche; sin él, el motor empaquetado
# se niega a lanzar la CLI. aplicar-parche.mjs comprueba los SHA-256 y no sube al repo que contiene el
# bundle. No hay variable ni ruta para saltárselo (I4, I11).
parchear_hyperframes() {
  [ "$(node -p "require('./$DEST/app/node_modules/hyperframes/package.json').version")" = "$HYPERFRAMES_VERSION" ]     || falla "el bundle no trae hyperframes $HYPERFRAMES_VERSION"
  node "$MOTOR/scripts/aplicar-parche.mjs" "$DEST/app"     || falla "el parche de HyperFrames no se aplicó en el bundle (I3)"
}

echo "== Limpieza"
rm -rf "$DEST" src-tauri/target/release/video-engine
mkdir -p "$DEST"/{node,app,ffmpeg,LICENSES}

echo "== Motor: build"
# dist se borra antes: tsc no elimina los .js de fuentes que ya no existen. Este npm ci (de
# desarrollo, no se empaqueta) tampoco ejecuta scripts de terceros (SEO-134): solo se lanzan, a
# mano, los dos que hacen falta. El de esbuild (tsx/vitest), que valida su binario, y el
# postinstall propio, que aplica el parche de HyperFrames para los tests. El lockfile fija
# versión e integridad de cada paquete.
(cd "$MOTOR" && rm -rf dist && npm ci --ignore-scripts --no-audit --no-fund \
  && npm rebuild esbuild && npm run postinstall && npm run build)
[ "$(cd "$MOTOR" && node -p 'require("./node_modules/hyperframes/package.json").version')" = "$HYPERFRAMES_VERSION" ] \
  || falla "video-mcp-server no usa hyperframes $HYPERFRAMES_VERSION"

echo "== Motor: copia y dependencias de producción"
cp -r "$MOTOR/dist" "$DEST/app/dist"
cp "$MOTOR/package.json" "$MOTOR/package-lock.json" "$DEST/app/"
mkdir -p "$DEST/app/patches" && cp "$MOTOR/patches/hyperframes+$HYPERFRAMES_VERSION.sha256.json" "$DEST/app/patches/"
# plantilla y catalogo: solo lo versionado (nada de salidas locales que se hayan colado).
git -C "$MOTOR" ls-files -z plantilla catalogo | tar -C "$MOTOR" --null -T - -cf - | tar -C "$DEST/app" -xf -
# --ignore-scripts: ningún script de instalación de terceros se ejecuta al empaquetar; los binarios
# nativos (sharp, esbuild, lightningcss…) llegan como paquetes opcionales precompilados.
(cd "$DEST/app" && npm ci --omit=dev --ignore-scripts --no-audit --no-fund)
parchear_hyperframes
rm "$DEST/app/package-lock.json"
# I12 (SEO-113): hyperframes trae copias de GSAP que solo usa Studio. dist/vendor/npm y dist/studio no están en el
# manifiesto de SHA-256 y el render no los carga. Se busca la cabecera de licencia, no la palabra GreenSock: un chunk
# que no se puede borrar (chunk-2MLMO25E.js) la nombra en detectores de código. Control positivo: la misma búsqueda
# tiene que ver la copia de muestra antes de borrarla; si no la ve, la puerta no mide nada.
LICENCIA_GSAP='Copyright [0-9-]+, GreenSock|gsap\.com/standard-license'
HF_APP="$DEST/app/node_modules/hyperframes/dist"
grep -IqE "$LICENCIA_GSAP" "$HF_APP/vendor/npm/gsap@3.15.0/dist/gsap.min.js" || falla "la búsqueda de la licencia de GSAP no ve la copia de muestra (I12)"
rm -rf "$HF_APP/vendor/npm" "$HF_APP/studio"
rc=0
grep -rIlE "$LICENCIA_GSAP" "$DEST/app" || rc=$?
[ "$rc" -eq 1 ] || falla "el bundle lleva GSAP, o la búsqueda falló (I12)"
# three147: el motor solo copia build/three.min.js (composicion.ts, con SHA-256 fijado). examples/ (~30 MB) trae
# rutas de más de 140 caracteres que, desde un worktree profundo, pasan del MAX_PATH de 260 y makensis aborta.
rm -rf "$DEST/app/node_modules/three147/examples"
[ -f "$DEST/app/node_modules/three147/build/three.min.js" ] || falla "falta three147/build/three.min.js en el bundle"

echo "== Node $NODE_VERSION"
sumas=$(bajar "node-$NODE_VERSION" "https://nodejs.org/dist/v$NODE_VERSION/SHASUMS256.txt" SHASUMS256.txt)
firma=$(bajar "node-$NODE_VERSION" "https://nodejs.org/dist/v$NODE_VERSION/SHASUMS256.txt.sig" SHASUMS256.txt.sig)
verificar_sumas_node "$sumas" "$firma" "$NODE_GPG_CLAVE" "$NODE_GPG_HUELLA" "$NODE_ZIP" "$NODE_SHA256"
zip=$(descargar "node-$NODE_VERSION" "$NODE_URL" "$NODE_ZIP" "$NODE_SHA256")
x=$(extraer "$zip")
cp "$x/node-v$NODE_VERSION-win-x64/node.exe" "$DEST/node/node.exe"
cp "$x/node-v$NODE_VERSION-win-x64/LICENSE" "$DEST/LICENSES/node-LICENSE.txt"
[ "$("$DEST/node/node.exe" --version | tr -d '\r')" = "v$NODE_VERSION" ] || falla "node.exe no es v$NODE_VERSION"

echo "== ffmpeg LGPL propio $FFMPEG_VERSION"
[ -n "${FFMPEG_LGPL_DIR:-}" ] || falla "falta FFMPEG_LGPL_DIR (carpeta con el ffmpeg de video-mcp-server/ffmpeg-build, ver su LEEME): hasta la release de CI no hay descarga"
origen=$(cygpath -u "$FFMPEG_LGPL_DIR")
# Se comprueban las copias, no el origen: lo que se empaqueta es lo que se verificó.
cp "$origen/ffmpeg.exe" "$origen/ffprobe.exe" "$DEST/ffmpeg/"
comprobar_sha "$DEST/ffmpeg/ffmpeg.exe" "$FFMPEG_SHA256"
comprobar_sha "$DEST/ffmpeg/ffprobe.exe" "$FFPROBE_SHA256"
# La carpeta lleva exactamente esos dos ficheros: el motor rechaza cualquier otro (DLL plantada, I4).
[ "$(ls -A "$DEST/ffmpeg" | sort | paste -sd' ' -)" = "ffmpeg.exe ffprobe.exe" ] || falla "la carpeta ffmpeg del bundle tiene ficheros de más"
codificadores=$("$DEST/ffmpeg/ffmpeg.exe" -hide_banner -encoders)
for prohibido in libx264 libx264rgb libx265 libopenh264 libmp3lame; do
  ! grep -qE "^\s*\S+\s+$prohibido\s" <<<"$codificadores" || falla "el ffmpeg del bundle lista $prohibido (debe ser el LGPL propio)"
done
# sin_lame sobre el artefacto (W3.2), no solo sobre src/: el motor empaquetado no pide libmp3lame.
rc=0
grep -rIl libmp3lame "$DEST/app/dist" || rc=$?
[ "$rc" -eq 1 ] || falla "el dist/ del bundle nombra libmp3lame, o la búsqueda falló (W3.2)"
for f in "$origen"/LICENSES/*.txt; do cp "$f" "$DEST/LICENSES/ffmpeg-$(basename "$f")"; done
cp "$origen/LEEME-FFMPEG.txt" "$DEST/LICENSES/ffmpeg-LEEME.txt"
version=$("$DEST/ffmpeg/ffmpeg.exe" -hide_banner -version)
! grep -q -e '--enable-gpl' -e '--enable-nonfree' <<<"$version" || falla "el ffmpeg del bundle es GPL o nonfree"
grep -e '^ffmpeg version' -e '^configuration:' <<<"$version" > "$DEST/LICENSES/ffmpeg-version.txt"

echo "== Licencias"
M="$DEST/app/node_modules"
{
  echo "hyperframes $HYPERFRAMES_VERSION — Apache-2.0 — https://github.com/heygen-com/hyperframes"
  echo "(El paquete de npm no incluye el fichero; texto tomado del repositorio en la etiqueta v$HYPERFRAMES_VERSION.)"
  echo
  cat "$LICENCIAS/hyperframes-$HYPERFRAMES_VERSION-LICENSE.txt"
} > "$DEST/LICENSES/hyperframes-LICENSE.txt"
cp "$M/three/LICENSE" "$DEST/LICENSES/three-LICENSE.txt"
[ "$(node -p "require('./$M/puppeteer-core/package.json').version")" = "$PUPPETEER_CORE_VERSION" ] \
  || falla "el bundle no trae puppeteer-core $PUPPETEER_CORE_VERSION: actualiza scripts/licencias/ (I12)"
{
  echo "puppeteer-core $PUPPETEER_CORE_VERSION — Apache-2.0 — https://github.com/puppeteer/puppeteer"
  echo "(El paquete de npm no incluye el fichero; texto tomado del repositorio en la etiqueta puppeteer-core-v$PUPPETEER_CORE_VERSION.)"
  echo
  cat "$LICENCIAS/puppeteer-core-$PUPPETEER_CORE_VERSION-LICENSE.txt"
} > "$DEST/LICENSES/puppeteer-core-LICENSE.txt"
cp "$M/three147/LICENSE" "$DEST/LICENSES/three-0.147-LICENSE.txt"
for fuente in anton inter-tight jetbrains-mono; do
  cp "$M/@fontsource/$fuente/LICENSE" "$DEST/LICENSES/fuente-$fuente-OFL.txt"
done
cp "$MOTOR/catalogo/compositions/assets/fonts/Geist-OFL.txt" "$DEST/LICENSES/fuente-geist-OFL.txt"
cp "$MOTOR/catalogo/compositions/assets/fonts/OFL.txt" "$DEST/LICENSES/fuente-recursive-OFL.txt"
cp "$MOTOR/plantilla/vendor/shaders.THIRD-PARTY-LICENSES.txt" "$DEST/LICENSES/shaders-THIRD-PARTY-LICENSES.txt"
{
  echo "Motor de vídeo de SEO Studio — piezas de terceros"
  echo
  echo "Node.js v$NODE_VERSION win-x64   $NODE_URL"
  echo "  SHA-256 $NODE_SHA256"
  echo "ffmpeg $FFMPEG_VERSION LGPL-2.1-o-posterior, build propio y reproducible (sin libx264 ni libopenh264):"
  echo "  ver ffmpeg-LEEME.txt (código fuente correspondiente y cómo sustituirlo)"
  echo "  SHA-256 ffmpeg.exe $FFMPEG_SHA256"
  echo "  SHA-256 ffprobe.exe $FFPROBE_SHA256"
  echo "hyperframes $HYPERFRAMES_VERSION (Apache-2.0) y el resto de dependencias de npm: cada"
  echo "  paquete conserva su licencia en app/node_modules/<paquete>/."
  echo
  echo "Mapa de España (es-atlas): datos derivados del Instituto Geográfico Nacional (IGN),"
  echo "  licencia CC BY 4.0 — © Instituto Geográfico Nacional. Mapa del mundo (world-atlas):"
  echo "  Natural Earth, dominio público."
} > "$DEST/LICENSES/LEEME.txt"

echo "== Listo"
[ ! -e "$DEST/browser" ] || falla "el bundle no debe llevar navegador (I12)"
[ -s "$DEST/LICENSES/puppeteer-core-LICENSE.txt" ] || falla "falta LICENSES/puppeteer-core-LICENSE.txt (I12)"
du -sh "$DEST"/*
LISTO=1
echo "Motor de vídeo listo en $DEST ($(du -sh "$DEST" | cut -f1))"
