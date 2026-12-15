#!/usr/bin/env bash
# parchear_hyperframes de prepare-video-engine.sh, sin red: extrae la función y la prueba sobre un árbol
# simulado (parche de una línea) dentro de un repo git, como el bundle dentro del checkout.
#   bash app-ui/scripts/prepare-video-engine.test.sh
set -euo pipefail
SCRIPT="$(cd "$(dirname "$0")" && pwd)/prepare-video-engine.sh"
APLICAR="$(dirname "$SCRIPT")/../../video-mcp-server/scripts/aplicar-parche.mjs"
FALLOS=0
ok() { echo "  ok    $1"; }
mal() { echo "  FALLO $1"; FALLOS=$((FALLOS + 1)); }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
git init -q "$TMP"
mkdir -p "$TMP/app-ui" "$TMP/video-mcp-server/scripts" "$TMP/video-mcp-server/patches"
cd "$TMP/app-ui"

HYPERFRAMES_VERSION=0.8.206
MOTOR=../video-mcp-server
DEST=src-tauri/binaries/video-engine
HF=$DEST/app/node_modules/hyperframes
JSON=$MOTOR/patches/hyperframes+$HYPERFRAMES_VERSION.sha256.json
eval "$(sed -n -e '/^falla()/p' -e '/^parchear_hyperframes()/,/^}/p' "$SCRIPT")"
declare -F parchear_hyperframes falla >/dev/null || { echo "No pude extraer las funciones de $SCRIPT"; exit 1; }

cat >"$MOTOR/patches/hyperframes+$HYPERFRAMES_VERSION.patch" <<'FIN'
diff --git a/node_modules/hyperframes/dist/cli.js b/node_modules/hyperframes/dist/cli.js
--- a/node_modules/hyperframes/dist/cli.js
+++ b/node_modules/hyperframes/dist/cli.js
@@ -1 +1 @@
-original
+parcheado
FIN
SHA_CLI=$(printf 'parcheado\n' | sha256sum | cut -d' ' -f1)
SHA_BIN=$(printf 'bin\n' | sha256sum | cut -d' ' -f1)
printf '{"version":"%s","ficheros":{"dist/cli.js":"%s"},"sinParche":{"bin/hyperframes.mjs":"%s"}}\n' \
  "$HYPERFRAMES_VERSION" "$SHA_CLI" "$SHA_BIN" >"$JSON"

# Árbol del bundle recién salido de npm ci: sin parche.
arbol() {
  rm -rf "$DEST"
  mkdir -p "$HF/dist" "$HF/bin"
  printf '{"version":"%s"}\n' "$HYPERFRAMES_VERSION" >"$HF/package.json"
  printf 'original\n' >"$HF/dist/cli.js"
  printf 'bin\n' >"$HF/bin/hyperframes.mjs"
}
# probar "descripción" CÓDIGO_ESPERADO TEXTO_ESPERADO CONTENIDO_FINAL_DE_CLI: en un subproceso, porque
# `falla` hace exit.
probar() {
  local salida codigo=0
  salida=$(parchear_hyperframes 2>&1) || codigo=$?
  if [ "$codigo" = "$2" ] && grep -q "$3" <<<"$salida" && [ "$(cat "$HF/dist/cli.js")" = "$4" ]; then ok "$1"; else
    mal "$1 (código $codigo, cli.js: $(cat "$HF/dist/cli.js")): $salida"
  fi
}

echo "== parchear_hyperframes"
cp "$APLICAR" "$MOTOR/scripts/aplicar-parche.mjs"

arbol
probar "aplica el parche dentro de un repo (GIT_CEILING_DIRECTORIES)" 0 "" parcheado
probar "repetirlo es idempotente" 0 "" parcheado

arbol
printf '{"version":"0.0.1"}\n' >"$HF/package.json"
probar "otra versión de hyperframes aborta antes de aplicar" 1 "no trae hyperframes" original

arbol
printf 'otra cosa\n' >"$HF/dist/cli.js"
probar "un dist que no casa con el parche aborta" 1 "no se aplicó" "otra cosa"

arbol
printf 'bin cambiado\n' >"$HF/bin/hyperframes.mjs"
probar "un fichero sinParche con otro hash aborta" 1 "SHA-256 inesperado" parcheado

echo "== Negativo real (R0 M10): sin GIT_CEILING_DIRECTORIES git se salta el parche en silencio"
sed -e 's/GIT_CEILING_DIRECTORIES: path.dirname(raiz)//' "$APLICAR" >"$MOTOR/scripts/aplicar-parche.mjs"
if cmp -s "$APLICAR" "$MOTOR/scripts/aplicar-parche.mjs"; then mal "la copia conserva el techo"; else ok "la copia no lleva el techo"; fi
arbol
probar "el SHA-256 lo detecta y aborta, con el dist sin tocar" 1 "SHA-256 inesperado" original

echo "== Lugar de la llamada en el script"
linea() { grep -nx -m1 -- "$1" "$SCRIPT" | cut -d: -f1 || true; }
ci=$(linea '(cd "$DEST/app" && npm ci --omit=dev --ignore-scripts --no-audit --no-fund)')
llamada=$(linea 'parchear_hyperframes')
borrado=$(linea 'rm "$DEST/app/package-lock.json"')
if [ -n "$ci" ] && [ -n "$llamada" ] && [ "$ci" -lt "$llamada" ] && [ "$llamada" -lt "$borrado" ]; then
  ok "se llama tras el npm ci de producción"
else
  mal "orden: npm ci=$ci llamada=$llamada borrado=$borrado"
fi

echo "== Retirada de GSAP (I12, R2-L2)"
# El bloque real del script, entre LICENCIA_GSAP= y su comprobación, sobre un árbol simulado.
BLOQUE_GSAP=$(sed -n '/^LICENCIA_GSAP=/,/^\[ "\$rc" -eq 1 \]/p' "$SCRIPT")
grep -q 'rm -rf "\$HF_APP/vendor/npm" "\$HF_APP/studio"' <<<"$BLOQUE_GSAP" || mal "no pude extraer el bloque de GSAP"
CABECERA='/*! GSAP 3.15.0 https://gsap.com | Copyright 2008-2025, GreenSock. Subject to https://gsap.com/standard-license */'
arbol_gsap() {
  rm -rf "$DEST"
  mkdir -p "$HF/dist/vendor/npm/gsap@3.15.0/dist" "$HF/dist/studio/assets"
  printf '%s\n' "$CABECERA" >"$HF/dist/vendor/npm/gsap@3.15.0/dist/gsap.min.js"
  printf '%s\n' "$CABECERA" >"$HF/dist/studio/assets/index.js"
  # Como chunk-2MLMO25E.js: nombra GreenSock sin llevar la cabecera de licencia; no debe hacer saltar la puerta.
  printf 'const detector = /GreenSock|gsap/;\n' >"$HF/dist/chunk-detector.js"
}
# probar_gsap "descripción" CÓDIGO_ESPERADO TEXTO_ESPERADO: en un subproceso, porque `falla` hace exit.
probar_gsap() {
  local salida codigo=0
  salida=$( (eval "$BLOQUE_GSAP") 2>&1) || codigo=$?
  if [ "$codigo" = "$2" ] && grep -q "$3" <<<"$salida"; then ok "$1"; else mal "$1 (código $codigo): $salida"; fi
}
arbol_gsap
probar_gsap "retira vendor/npm y studio y la puerta pasa" 0 ""
if [ -e "$HF/dist/vendor/npm" ] || [ -e "$HF/dist/studio" ] || [ ! -f "$HF/dist/chunk-detector.js" ]; then
  mal "el árbol no quedó como debe tras la retirada"
else ok "solo se borra lo de Studio; el chunk que nombra GreenSock se queda"; fi
arbol_gsap
mkdir -p "$HF/dist/otro" && printf '%s\n' "$CABECERA" >"$HF/dist/otro/gsap.js"
probar_gsap "una copia de GSAP fuera de vendor/studio aborta" 1 "el bundle lleva GSAP"
arbol_gsap
rm "$HF/dist/vendor/npm/gsap@3.15.0/dist/gsap.min.js"
probar_gsap "sin la copia de muestra el control positivo aborta" 1 "no ve la copia de muestra"
gsap=$(grep -n -m1 '^LICENCIA_GSAP=' "$SCRIPT" | cut -d: -f1 || true)
if [ -n "$gsap" ] && [ -n "$llamada" ] && [ "$llamada" -lt "$gsap" ]; then ok "se retira tras aplicar el parche"; else
  mal "orden: parche=$llamada gsap=$gsap"
fi

echo "== verificar_sumas_node (I9, SEO-118): firma de SHASUMS256.txt con claves efímeras, sin red"
eval "$(sed -n '/^verificar_sumas_node()/,/^}/p' "$SCRIPT")"
declare -F verificar_sumas_node >/dev/null || { echo "No pude extraer verificar_sumas_node de $SCRIPT"; exit 1; }
G=$TMP/gpg-prueba; mkdir -p "$G"; chmod 700 "$G"
gpgp() { GNUPGHOME=$G gpg --batch --quiet --pinentry-mode loopback --passphrase '' "$@"; }
gpgp --quick-gen-key 'Releaser de prueba <r@prueba.invalid>' ed25519 sign never
gpgp --quick-gen-key 'Atacante de prueba <a@prueba.invalid>' ed25519 sign never
huella() { GNUPGHOME=$G gpg --batch --with-colons --list-keys "$1" | awk -F: '/^fpr/ {print $10; exit}'; }
BUENA=$(huella r@prueba.invalid); MALA=$(huella a@prueba.invalid)
gpgp --armor --export "$BUENA" >"$TMP/buena.asc"
gpgp --armor --export "$MALA" >"$TMP/mala.asc"
cat "$TMP/buena.asc" "$TMP/mala.asc" >"$TMP/dos.asc"
SHA_ZIP=$(printf 'zip\n' | sha256sum | cut -d' ' -f1)
printf '%s  node-vX-win-x64.zip\n%s  node-vX-linux-x64.tar.xz\n' "$SHA_ZIP" "$SHA_BIN" >"$TMP/SHASUMS256.txt"
firmar() { rm -f "$2"; gpgp --local-user "$1" ${3:+--digest-algo "$3"} --detach-sign -o "$2" "$TMP/SHASUMS256.txt"; }
firmar "$BUENA" "$TMP/buena.sig"
firmar "$MALA" "$TMP/mala.sig"
firmar "$BUENA" "$TMP/sha1.sig" SHA1
# probar_node "descripción" CÓDIGO TEXTO SUMAS FIRMA CLAVE HUELLA SHA
probar_node() {
  local salida codigo=0
  salida=$( (verificar_sumas_node "$4" "$5" "$6" "$7" node-vX-win-x64.zip "$8") 2>&1) || codigo=$?
  if [ "$codigo" = "$2" ] && grep -q "$3" <<<"$salida"; then ok "$1"; else mal "$1 (código $codigo): $salida"; fi
}
S=$TMP/SHASUMS256.txt
probar_node "firma del releaser y SHA-256 fijado: pasa" 0 "" "$S" "$TMP/buena.sig" "$TMP/buena.asc" "$BUENA" "$SHA_ZIP"
probar_node "firma de otra clave: aborta" 1 "gpg rechaza la firma" "$S" "$TMP/mala.sig" "$TMP/buena.asc" "$BUENA" "$SHA_ZIP"
probar_node "fichero de claves con otra huella: aborta" 1 "no la huella fijada" "$S" "$TMP/mala.sig" "$TMP/mala.asc" "$BUENA" "$SHA_ZIP"
probar_node "fichero con dos claves primarias: aborta" 1 "exactamente una clave primaria" "$S" "$TMP/buena.sig" "$TMP/dos.asc" "$BUENA" "$SHA_ZIP"
probar_node "SHA-256 fijado distinto del firmado: aborta" 1 "otro SHA-256" "$S" "$TMP/buena.sig" "$TMP/buena.asc" "$BUENA" "$SHA_BIN"
probar_node "firma con resumen SHA-1: aborta" 1 "se exige SHA-256" "$S" "$TMP/sha1.sig" "$TMP/buena.asc" "$BUENA" "$SHA_ZIP"
cp "$S" "$TMP/SHASUMS256.orig"
printf '%s  node-vX-win-x64.zip\n' "$SHA_BIN" >>"$S"
probar_node "SHASUMS manipulado tras firmar: aborta" 1 "gpg rechaza la firma" "$S" "$TMP/buena.sig" "$TMP/buena.asc" "$BUENA" "$SHA_ZIP"
cp "$TMP/SHASUMS256.orig" "$S"
printf '%s  node-vX-linux-x64.tar.xz\n' "$SHA_BIN" >"$S"; firmar "$BUENA" "$TMP/sin-zip.sig"
probar_node "SHASUMS firmado sin la línea del zip: aborta" 1 "exactamente una vez" "$S" "$TMP/sin-zip.sig" "$TMP/buena.asc" "$BUENA" "$SHA_ZIP"
printf '%s  node-vX-win-x64.zip\n%s  node-vX-win-x64.zip\n' "$SHA_ZIP" "$SHA_ZIP" >"$S"; firmar "$BUENA" "$TMP/doble.sig"
probar_node "SHASUMS firmado con el zip dos veces: aborta" 1 "exactamente una vez" "$S" "$TMP/doble.sig" "$TMP/buena.asc" "$BUENA" "$SHA_ZIP"
GNUPGHOME=$G gpgconf --kill all 2>/dev/null || true

echo "== Ancla real de Node (I9): la clave versionada es la de la huella fijada"
HUELLA_FIJADA=$(sed -n 's/^NODE_GPG_HUELLA=//p' "$SCRIPT")
CLAVE_REAL="$(dirname "$SCRIPT")/claves/node-$HUELLA_FIJADA.asc"
G2=$TMP/gpg-real; mkdir -p "$G2"; chmod 700 "$G2"
real=$(GNUPGHOME=$G2 gpg --batch --quiet --import "$CLAVE_REAL" 2>/dev/null && GNUPGHOME=$G2 gpg --batch --with-colons --list-keys | awk -F: '/^pub/ {p = 1; next} p && /^fpr/ {print $10; p = 0}')
GNUPGHOME=$G2 gpgconf --kill all 2>/dev/null || true
if [ -n "$HUELLA_FIJADA" ] && [ "$real" = "$HUELLA_FIJADA" ]; then ok "claves/node-$HUELLA_FIJADA.asc tiene una sola primaria y es esa"; else mal "clave real: '$real', fijada: '$HUELLA_FIJADA'"; fi
v=$(grep -n -m1 'verificar_sumas_node "\$sumas"' "$SCRIPT" | cut -d: -f1 || true)
d=$(grep -n -m1 'zip=\$(descargar "node-' "$SCRIPT" | cut -d: -f1 || true)
if [ -n "$v" ] && [ -n "$d" ] && [ "$v" -lt "$d" ]; then ok "la firma se verifica antes de abrir el zip"; else mal "orden: firma=$v zip=$d"; fi

echo "== Licencia de puppeteer-core (I12, SEO-118)"
PV=$(sed -n 's/^PUPPETEER_CORE_VERSION=//p' "$SCRIPT")
LIC="$(dirname "$SCRIPT")/licencias/puppeteer-core-$PV-LICENSE.txt"
if [ -n "$PV" ] && grep -q 'Apache License' "$LIC" && grep -q 'Version 2.0, January 2004' "$LIC"; then ok "licencias/puppeteer-core-$PV-LICENSE.txt es la Apache-2.0"; else mal "falta o no es Apache-2.0: $LIC"; fi
LOCK_PV=$(grep -A1 '"node_modules/puppeteer-core": {' "$(dirname "$SCRIPT")/../../video-mcp-server/package-lock.json" | sed -n 's/.*"version": "\(.*\)".*/\1/p')
if [ "$LOCK_PV" = "$PV" ]; then ok "la versión fijada coincide con el lockfile del motor ($PV)"; else mal "lockfile $LOCK_PV, script $PV"; fi
if grep -q '> "$DEST/LICENSES/puppeteer-core-LICENSE.txt"' "$SCRIPT"; then ok "el script la copia a LICENSES/"; else mal "el script no copia la licencia de puppeteer-core"; fi

if [ "$FALLOS" -gt 0 ]; then echo "$FALLOS fallo(s)"; exit 1; fi
echo "Todos los tests pasan."
