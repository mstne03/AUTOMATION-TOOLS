"""Cliente del motor de vídeo (`video-mcp-server`, Node) como proceso hijo MCP por stdio (D1).

El backend no importa el motor: lo lanza como hijo y le habla por la entrada/salida estándar
(sin puertos). Las rutas REST llaman a `MotorVideo.llamar`; el modelo no ve estas tools (D2).

Ciclo de vida:
- Arranque perezoso en la primera llamada. Un `asyncio.Lock` protege solo el arranque, así
  que varias llamadas simultáneas con el motor parado lanzan un único proceso.
- Una tarea propietaria por proceso mantiene el `AsyncExitStack` con `stdio_client` y la
  `ClientSession`: los cancel scopes de anyio deben entrar y salir en la misma tarea, y una
  petición HTTP no puede ser dueña de un proceso que sobrevive a la petición.
- Si el hijo muere o una llamada vence su timeout, la sesión se descarta (se cierra stdin y,
  pasado el margen del SDK, se mata el árbol con su Job Object) y la siguiente llamada relanza.
- En Windows el SDK mete al hijo en un Job Object propio (KILL_ON_JOB_CLOSE), anidado en el
  del sidecar: muere con la app aunque el backend no llegue a llamar a `cerrar()`.
- El hijo hereda solo el entorno mínimo de `get_default_environment()` más `entorno_motor()`:
  ningún secreto del backend llega al motor salvo la clave de ElevenLabs, y solo si existe.
- Navegador del render: siempre la ruta fija de `navegador` (el CfT que el backend descarga en el
  primer uso) y su manifiesto, exista o no; nunca uno del bundle, del entorno ni de una caché.
- `stderr` del hijo → logger `app_backend.video`, con la clave de ElevenLabs ocultada.
"""

import asyncio
import contextvars
import json
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path

import anyio
import mcp.client.stdio as _stdio
from mcp import ClientSession, MCPError, StdioServerParameters, stdio_client
from mcp_types import CONNECTION_CLOSED, ImageContent, TextContent

from app_backend import config, navegador

log = logging.getLogger("app_backend.video")

MENSAJE_DETENIDO = "El motor de vídeo se ha detenido; se relanzará en la siguiente acción."
TIMEOUT_ARRANQUE = 60.0  # spawn + initialize; Node con node_modules en frío tarda unos segundos
TIMEOUT_CIERRE = 15.0  # el SDK acota su apagado a ~5 s (stdin cerrado, espera, kill del árbol)
# video_capacidades sin prueba de GPU guardada hace un render corto: en el peor caso, 240 s de
# render + 30 s de lectura del fotograma, y después las tres sondas de versión en paralelo (60 s
# como mucho) = 330 s. Se deja margen sobre eso: con un timeout menor el motor se reiniciaría sin
# guardar la prueba y la ruta fallaría siempre en máquinas lentas.
TIMEOUT_CAPACIDADES = 420.0
OCULTO = "***"
# Por el segundo proceso del motor: un render largo no tapa la vista previa ni la voz, y su timeout no
# los tumba. Los jobs de render viven en la memoria del proceso que los lanzó, así que lanzar y sondear
# van por el mismo canal. (`video_estado` ya no existe en el motor integrado.)
TOOLS_CANAL_RENDER = frozenset({"video_renderizar", "video_estado_render"})
MENSAJE_NO_INSTALADO = (
    "El módulo de vídeo no está instalado en esta versión de SEO Studio "
    "(llegará con una actualización)."
)


class MotorError(Exception):
    """Error legible para la UI. Nunca lleva la clave de ElevenLabs.

    `codigo` y `problemas` salen del bloque JSON de los errores tipados del motor (T4):
    `esquema`, `conflicto`, `no_encontrado`, `coste_cambiado`. `problemas` solo lleva
    `{ruta, codigo}`, nunca valores. Un error sin tipar tiene `codigo=None`.
    """

    def __init__(
        self, mensaje: str = "", codigo: str | None = None, problemas: list | None = None
    ) -> None:
        super().__init__(mensaje)
        self.codigo = codigo
        self.problemas = list(problemas or [])


class MotorNoDisponible(MotorError):
    """El motor no arranca o ha muerto."""


class MotorTimeout(MotorError):
    """Una llamada venció su timeout; el motor se ha reiniciado."""


class MotorOcupado(MotorTimeout):
    """Una llamada ajena venció su timeout mientras el motor tenía una generación o un render en curso.

    No se reinicia el proceso (cortaría la voz o el render de otro proyecto): solo falla esa llamada.
    """


@dataclass(frozen=True)
class RespuestaMotor:
    texto: str
    datos: dict | list | None
    imagen: tuple[str, str] | None  # (mime, base64)


# --------------------------------------------------------------- pid del hijo
# `stdio_client` no expone el proceso que lanza. Envolvemos su función de spawn para anotar el
# proceso solo cuando la llamada viene de nuestra tarea propietaria (ContextVar); el resto de
# usos de `stdio_client` no cambian. Si una versión futura del SDK renombra la función, `pid`
# queda en None y `test_arranque_perezoso` lo detecta.
_proceso_lanzado: contextvars.ContextVar[list | None] = contextvars.ContextVar(
    "app_backend_video_proceso", default=None
)
_spawn_original = getattr(_stdio, "_create_platform_compatible_process", None)

if _spawn_original is not None:

    async def _spawn_anotado(*args, **kwargs):
        proceso = await _spawn_original(*args, **kwargs)
        caja = _proceso_lanzado.get()
        if caja is not None:
            caja.append(proceso)
        return proceso

    _stdio._create_platform_compatible_process = _spawn_anotado
else:  # pragma: no cover - depende de la versión del SDK
    log.warning(
        "mcp.client.stdio sin _create_platform_compatible_process: MotorVideo.pid será None."
    )


def _error_tipado(textos: list[str], clave: str | None) -> tuple[str | None, list]:
    """`(codigo, problemas)` del bloque JSON `{codigo, problemas}` de un error tipado, si lo hay."""
    for t in reversed(textos):
        try:
            v = json.loads(_ocultar(t, clave))
        except ValueError:
            continue
        if isinstance(v, dict) and isinstance(v.get("codigo"), str):
            problemas = [
                {"ruta": str(p.get("ruta", ""))[:80], "codigo": str(p.get("codigo", ""))[:60]}
                for p in (v.get("problemas") or [])[:50]
                if isinstance(p, dict)
            ]
            return v["codigo"], problemas
    return None, []


def _ocultar(texto: str, clave: str | None) -> str:
    return texto.replace(clave, OCULTO) if clave else texto


def _lector_stderr(fd: int, clave: str | None) -> None:
    """Hilo: vuelca el stderr del hijo al log, línea a línea, con la clave ocultada."""
    try:
        with open(fd, "rb") as f:
            for linea in f:
                texto = linea.decode("utf-8", "replace").rstrip()
                if texto:
                    log.info("motor: %s", _ocultar(texto, clave))
    except (OSError, ValueError):
        pass


class _Sesion:
    """Un proceso del motor con su sesión MCP, propiedad de una sola tarea asyncio."""

    def __init__(self) -> None:
        self.listo: asyncio.Future[ClientSession] = asyncio.get_running_loop().create_future()
        self.parar = asyncio.Event()
        self.proceso = None
        self.tarea: asyncio.Task | None = None
        self.clave: str | None = None
        # I7 (SEO-118): foto del árbol del motor justo antes de cerrarlo, para rematar en POSIX lo que el SDK no alcanza.
        self.arbol: list[tuple[int, str]] = []

    def viva(self) -> bool:
        if self.tarea is None or self.tarea.done() or self.parar.is_set():
            return False
        if self.listo.done() and self.listo.exception() is not None:
            return False
        return self.proceso is None or self.proceso.returncode is None


async def _esperar_parada_o_muerte(s: _Sesion) -> None:
    """Espera `parar` o la muerte del motor, lo que llegue antes.

    Sin esto el Job Object (la salida del `async with`) no se cerraba hasta la siguiente llamada, aunque el
    motor ya hubiera muerto. Si murió solo (nadie pidió parar), se avisa una sola vez y se marca la sesión como
    parada: la siguiente llamada relanza. Un cierre normal (`parar` ya puesto) no avisa.
    """
    esperas = {asyncio.ensure_future(s.parar.wait())}
    if s.proceso is not None:
        esperas.add(asyncio.ensure_future(s.proceso.wait()))
    try:
        await asyncio.wait(esperas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for e in esperas:
            e.cancel()
        await asyncio.gather(*esperas, return_exceptions=True)
    if not s.parar.is_set():
        codigo = s.proceso.returncode if s.proceso is not None else None
        log.warning(
            "El motor de vídeo terminó por su cuenta (código %s); se relanzará en la siguiente llamada.",
            codigo,
        )
        s.parar.set()


class MotorVideo:
    def __init__(
        self,
        comando: list[str],
        cwd: Path,
        env: Callable[[], dict[str, str]],
        timeout_llamada: float = 120.0,
        actividad: Callable[[], bool] | None = None,
    ) -> None:
        if not comando:
            raise ValueError("comando vacío")
        self._comando = [str(c) for c in comando]
        self._cwd = Path(cwd)
        self._env = env
        self._timeout = timeout_llamada
        # `actividad()`: ¿hay trabajo largo en curso fuera de este objeto (voz o render de algún proyecto)? Mientras lo haya,
        # el timeout de una llamada ajena no reinicia el proceso (revisión T11, Medium 1).
        self._actividad = actividad
        self._protegidas = (
            0  # llamadas largas en vuelo (`protegida=True`); solo se toca desde el bucle de eventos
        )
        self._lock = asyncio.Lock()
        self._sesion: _Sesion | None = None

    @property
    def pid(self) -> int | None:
        s = self._sesion
        if s is None or s.proceso is None or not s.viva():
            return None
        return s.proceso.pid

    def pids_conocidos(self) -> list[int]:
        """PID del proceso del motor y de sus descendientes (Chrome, ffmpeg) en este instante; vacío si no hay motor."""
        s = self._sesion
        if s is None or s.proceso is None:
            return []
        return [s.proceso.pid, *_descendientes(s.proceso.pid)]

    def en_actividad(self) -> bool:
        """¿Hay una llamada larga en vuelo o trabajo en curso que un reinicio cortaría?"""
        return self._protegidas > 0 or bool(self._actividad is not None and self._actividad())

    # ----------------------------------------------------------- llamadas

    async def llamar(
        self,
        tool: str,
        args: dict | None = None,
        timeout: float | None = None,
        protegida: bool = False,
    ) -> RespuestaMotor:
        """`protegida=True`: llamada larga que un reinicio cortaría (generar voz, muestra). Mientras esté en vuelo,
        el timeout de cualquier otra llamada falla esa llamada (`MotorOcupado`) pero no reinicia el proceso."""
        s, sesion = await self._sesion_lista()
        if protegida:
            self._protegidas += 1
        try:
            r = await self._esperar(s, sesion.call_tool(tool, args or {}), timeout, protegida)
        finally:
            if protegida:
                self._protegidas -= 1
        return self._respuesta(r, s.clave)

    async def herramientas(self) -> list[str]:
        """Nombres de las tools que expone el motor (diagnóstico); mismos errores que `llamar`."""
        s, sesion = await self._sesion_lista()
        r = await self._esperar(s, sesion.list_tools(), None)
        return [t.name for t in r.tools]

    async def _esperar(self, s: _Sesion, peticion, timeout: float | None, propia: bool = False):
        """Espera una petición MCP de la sesión `s` y traduce sus fallos a MotorError."""
        limite = self._timeout if timeout is None else timeout
        try:
            return await asyncio.wait_for(peticion, limite)
        except TimeoutError:
            # Una llamada colgada puede dejar la sesión a medias: se reinicia el proceso entero... salvo que ese reinicio
            # corte el trabajo de otro. Una llamada ajena no reinicia con trabajo en curso; una protegida que vence sí
            # (está colgada de verdad), pero solo si no hay otra protegida distinta en vuelo.
            otras = self._protegidas - (1 if propia else 0)
            if otras > 0 or (not propia and self.en_actividad()):
                log.warning(
                    "Motor de vídeo: la llamada no respondió en %g s; no se reinicia porque hay trabajo en curso.",
                    limite,
                )
                raise MotorOcupado(
                    f"El motor de vídeo no respondió en {limite:g} s (ocupado con otra tarea)."
                ) from None
            await self._descartar(s)
            raise MotorTimeout(f"El motor de vídeo no respondió en {limite:g} s.") from None
        except MCPError as e:
            if e.error.code == CONNECTION_CLOSED or not s.viva():
                await self._descartar(s)
                raise MotorNoDisponible(MENSAJE_DETENIDO) from None
            raise MotorError(_ocultar(e.error.message, s.clave)) from None
        except (
            anyio.ClosedResourceError,
            anyio.BrokenResourceError,
            anyio.EndOfStream,
            EOFError,
            ConnectionError,
        ):
            await self._descartar(s)
            raise MotorNoDisponible(MENSAJE_DETENIDO) from None

    @staticmethod
    def _respuesta(r, clave: str | None) -> RespuestaMotor:
        textos = [c.text for c in r.content if isinstance(c, TextContent)]
        texto = _ocultar(textos[0], clave) if textos else ""
        if r.is_error:
            codigo, problemas = _error_tipado(textos, clave)
            raise MotorError(
                texto or "El motor de vídeo devolvió un error sin detalle.", codigo, problemas
            )
        datos = None
        if len(textos) > 1:
            try:
                # La clave se oculta también en los datos: el JSON va tal cual a la respuesta HTTP.
                valor = json.loads(_ocultar(textos[-1], clave))
            except ValueError:
                valor = None
            if isinstance(valor, dict | list):
                datos = valor
        imagen = next(
            ((c.mime_type, c.data) for c in r.content if isinstance(c, ImageContent)), None
        )
        return RespuestaMotor(texto=texto, datos=datos, imagen=imagen)

    # ------------------------------------------------------ ciclo de vida

    async def _sesion_lista(self) -> tuple[_Sesion, ClientSession]:
        s = self._sesion
        if s is None or not s.viva() or not s.listo.done():
            async with self._lock:
                s = self._sesion
                if s is None or not s.viva():
                    if s is not None:
                        await self._descartar(s)
                    # El entorno verifica el navegador (hashea ~295 MB): fuera del bucle de eventos.
                    env = await asyncio.to_thread(self._env)
                    s = self._lanzar(env)
                    self._sesion = s
                # Escudo: si la petición que arranca se cancela, el arranque sigue en la tarea
                # propietaria y queda registrado para la siguiente llamada o para cerrar().
                try:
                    await asyncio.shield(s.listo)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001 - cualquier fallo de arranque
                    await self._descartar(s)
                    raise MotorNoDisponible(
                        f"No se pudo arrancar el motor de vídeo: {_ocultar(_describir(e), s.clave)}"
                    ) from None
        return s, s.listo.result()

    def _lanzar(self, env: dict[str, str]) -> _Sesion:
        s = _Sesion()
        s.clave = env.get("ELEVENLABS_API_KEY") or None
        params = StdioServerParameters(
            command=self._comando[0], args=self._comando[1:], env=env, cwd=self._cwd
        )
        s.tarea = asyncio.create_task(self._propietaria(s, params), name="motor-video")
        return s

    async def _propietaria(self, s: _Sesion, params: StdioServerParameters) -> None:
        """Dueña del proceso: entra y sale de stdio_client y ClientSession en esta misma tarea."""
        try:
            async with AsyncExitStack() as pila:
                # Salida en orden inverso: esto corre lo ÚLTIMO, cuando el SDK ya mató el grupo del motor (I7).
                pila.callback(_rematar_arbol, s)
                leer_fd, escribir_fd = os.pipe()
                threading.Thread(
                    target=_lector_stderr,
                    args=(leer_fd, s.clave),
                    name="motor-video-stderr",
                    daemon=True,
                ).start()
                # Solo envuelve el descriptor de la tubería (no bloquea); se cierra tras el spawn.
                errlog = open(escribir_fd, "w", encoding="utf-8")  # noqa: SIM115, ASYNC230
                caja: list = []
                token = _proceso_lanzado.set(caja)
                try:
                    lectura, escritura = await pila.enter_async_context(
                        stdio_client(params, errlog=errlog)
                    )
                finally:
                    _proceso_lanzado.reset(token)
                    # El hijo tiene su copia del extremo de escritura; cerrar la nuestra deja que
                    # el hilo lector vea EOF cuando el hijo (y sus descendientes) terminen.
                    errlog.close()
                s.proceso = caja[0] if caja else None
                sesion = await pila.enter_async_context(ClientSession(lectura, escritura))
                # Y esto lo PRIMERO al salir, con el motor aún vivo: después sus nietos ya no cuelgan de él.
                pila.callback(_fotografiar_arbol, s)
                with anyio.fail_after(TIMEOUT_ARRANQUE):
                    await sesion.initialize()
                log.info("Motor de vídeo arrancado (pid %s).", s.proceso.pid if s.proceso else "?")
                s.listo.set_result(sesion)
                await _esperar_parada_o_muerte(s)
        except BaseException as e:
            if not s.listo.done():
                s.listo.set_exception(
                    e if isinstance(e, Exception) else MotorNoDisponible(MENSAJE_DETENIDO)
                )
            elif not s.parar.is_set():
                log.warning("El motor de vídeo terminó: %s", _ocultar(_describir(e), s.clave))
            if not isinstance(e, Exception):
                raise
        finally:
            s.parar.set()
            if not s.listo.done():
                s.listo.set_exception(MotorNoDisponible(MENSAJE_DETENIDO))

    async def _descartar(self, s: _Sesion) -> None:
        """Para el proceso de `s` y espera a que la tarea propietaria lo haya cerrado."""
        if self._sesion is s:
            self._sesion = None
        s.parar.set()
        if s.tarea is None:
            return
        try:
            await asyncio.wait_for(asyncio.shield(s.tarea), TIMEOUT_CIERRE)
        except TimeoutError:
            log.warning("El motor de vídeo no terminó en %s s al cerrarlo.", TIMEOUT_CIERRE)
        except Exception as e:  # noqa: BLE001 - la tarea ya registró su fallo
            log.debug("Cierre del motor de vídeo: %s", _describir(e))

    async def cerrar(self) -> None:
        """Termina el proceso (y su árbol). Idempotente; sin efecto si nunca arrancó."""
        async with self._lock:
            s = self._sesion
            if s is not None:
                await self._descartar(s)


def _descendientes(raiz: int) -> list[int]:
    r"""PID de los descendientes de `raiz`: con psutil si está; si no, por /proc (solo Linux). Sin ninguno: vacío.

    En Windows no se lee `/proc` nunca: no existe, y en alguna máquina hay un `C:\proc` ajeno que Python resolvería. Allí el
    rastro de huérfanos es el barrido del motor (`video_barrer_procesos`), que busca por ruta de imagen.
    """
    try:
        import psutil

        return [p.pid for p in psutil.Process(raiz).children(recursive=True)]
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - el proceso pudo morir entre medias
        return []
    if sys.platform == "win32":
        return []
    proc = Path("/proc")
    if not proc.is_dir():
        return []
    hijos: dict[int, list[int]] = {}
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            stat = (d / "stat").read_text(encoding="utf-8", errors="replace")
            ppid = int(stat.rpartition(")")[2].split()[1])
        except (OSError, ValueError, IndexError):
            continue
        hijos.setdefault(ppid, []).append(int(d.name))
    salida, pila = [], [raiz]
    while pila:
        for h in hijos.get(pila.pop(), []):
            salida.append(h)
            pila.append(h)
    return salida


# ----------------------------------------------------- árbol en POSIX (I7, SEO-118)
# En POSIX el SDK cierra el motor con killpg sobre SU grupo de procesos. Puppeteer lanza Chrome con `detached: true`
# (otro grupo, otra sesión): sobreviviría al cierre como huérfano de init, con la GPU y la memoria cogidas. En Windows
# no pasa: el Job Object del SDK se lleva el árbol entero. Antes de cerrar se fotografían los descendientes del motor
# con su hora de arranque, y al final se mata con SIGKILL solo lo que siga vivo y sea el MISMO proceso (un PID
# reutilizado tiene otra hora de arranque y no se toca). Si el motor muere solo, sus nietos ya no cuelgan de él: ese
# caso lo cubre el barrido por imagen que hace el motor al arrancar (R0-6).


def _identidad(pid: int) -> str | None:
    """Hora de arranque de `pid` (distingue un PID reutilizado), o None si no existe o no se puede leer."""
    try:
        import psutil

        return repr(psutil.Process(pid).create_time())
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - el proceso pudo morir entre medias
        return None
    if sys.platform == "win32":
        return None
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        return stat.rpartition(")")[2].split()[19]  # campo 22, starttime
    except (OSError, IndexError):
        return None


def _fotografiar_arbol(s: _Sesion) -> None:
    if sys.platform == "win32" or s.proceso is None:
        return
    arbol = []
    for pid in _descendientes(s.proceso.pid):
        ident = _identidad(pid)
        if ident is not None:
            arbol.append((pid, ident))
    s.arbol = arbol


def _rematar_arbol(s: _Sesion) -> list[int]:
    """SIGKILL a los descendientes fotografiados que siguen vivos y son el mismo proceso. Devuelve los PID rematados."""
    rematados = []
    arbol, s.arbol = s.arbol, []
    for pid, ident in arbol:
        if _identidad(pid) != ident:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            continue
        rematados.append(pid)
    if rematados:
        log.warning("El motor de vídeo dejó %d procesos fuera de su grupo; rematados.", len(rematados))
    return rematados


def _describir(e: BaseException) -> str:
    """Mensaje corto de una excepción, desenvolviendo los ExceptionGroup de anyio."""
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    if isinstance(e, TimeoutError):
        return f"no respondió en {TIMEOUT_ARRANQUE:g} s"
    if isinstance(e, MCPError):
        return e.error.message
    return str(e) or type(e).__name__


# ------------------------------------------------------- comando y entorno


def comando_motor() -> tuple[list[str], Path]:
    """(argv, cwd) del motor. Congelado: el Node y el motor del bundle, siempre."""
    d = config.VIDEO_ENGINE_DIR
    if config.FROZEN:
        return [str(d / "node" / "node.exe"), str(d / "app" / "dist" / "index.js")], d / "app"
    propio = os.environ.get("APP_BACKEND_VIDEO_CMD")
    if propio:
        argv = json.loads(propio)
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("APP_BACKEND_VIDEO_CMD debe ser una lista JSON de cadenas.")
        return argv, config.STATE_DIR
    return ["node", str(d / "dist" / "index.js")], d


def motor_de(estado, tool: str) -> MotorVideo:
    """Canal de `tool`: los jobs viven en la memoria del proceso del canal de render."""
    return estado.motor_render if tool in TOOLS_CANAL_RENDER else estado.motor


def _sello(p: Path) -> tuple[int, int] | None:
    try:
        st = p.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def huella_capacidades() -> tuple:
    """Lo que, si cambia, cambia las capacidades del motor: ffmpeg, navegador y el interruptor de GPU.

    Barata a propósito (stat, sin hashear el navegador, que lo hace `entorno_motor` al arrancar).
    """
    ffmpeg = config.VIDEO_ENGINE_DIR / "ffmpeg" / "ffmpeg.exe"
    chrome = config.NAVEGADOR_DIR / config.NAVEGADOR_VERSION / config.NAVEGADOR_EXE
    return (
        os.environ.get("FFMPEG_DIR"),
        _sello(ffmpeg),
        _sello(chrome),
        # Solo llega al motor en desarrollo (`entorno_motor`); instalado no cambia nada.
        None if config.FROZEN else os.environ.get("VIDEO_FORZAR_SIN_GPU"),
    )


def capacidades_completas(datos: dict) -> bool:
    """¿El sondeo midió todo? El motor devuelve un dict válido aunque alguna sonda agote el tiempo.

    Sin `gpu.luminancia` la prueba de GPU no se midió (el motor tampoco la guarda en disco); sin
    `codificadores` falló su sondeo; sin `ffmpeg`, `ffmpeg -version` no respondió aunque el bundle lo
    trae. Un resultado así puede ser pasajero: cachearlo lo dejaría fijo toda la sesión.
    """
    gpu = datos.get("gpu")
    if not isinstance(gpu, dict) or gpu.get("luminancia") is None:
        return False
    if datos.get("codificadores") is None:  # [] es un sondeo válido: ningún codificador funciona
        return False
    bundle_ffmpeg = (config.VIDEO_ENGINE_DIR / "ffmpeg" / "ffmpeg.exe").is_file()
    return not (bundle_ffmpeg and not datos.get("ffmpeg"))


# ponytail: TTL fijo. El motor no distingue un fallo pasajero (una sonda que agotó el tiempo) de uno
# permanente (equipo sin GPU: el render con --browser-gpu falla siempre y nunca hay `luminancia`). Con
# 60 s, el degradado pasajero se corrige en un minuto y el permanente cuesta un sondeo por minuto, no uno
# por GET. Si hiciera falta afinar, que el motor marque el fallo como permanente y se cachee sin caducar.
TTL_CAPACIDADES_DEGRADADAS = 60.0


class CacheCapacidades:
    """`GET /video/capacidades` por sesión del sidecar (SEO-128): el sondeo cuesta ~4,6 s y ocupa al motor.

    Un cerrojo cubre el sondeo: dos llamadas a la vez no lanzan dos, la segunda espera y lee la caché.
    Un resultado completo (`capacidades_completas`) no caduca; uno degradado, a los
    `TTL_CAPACIDADES_DEGRADADAS` segundos. Un fallo no se guarda. Si cambia la huella, se vuelve a sondear.
    """

    def __init__(self) -> None:
        self._cerrojo = asyncio.Lock()
        self._huella: tuple | None = None
        self._datos: dict | None = None
        self._caduca: float | None = None  # None: no caduca

    async def obtener(self, sondear):
        async with self._cerrojo:
            huella = huella_capacidades()
            vigente = self._caduca is None or time.monotonic() < self._caduca
            if self._datos is not None and huella == self._huella and vigente:
                return self._datos
            datos = await sondear()
            self._datos, self._huella = datos, huella
            self._caduca = None if capacidades_completas(datos) else time.monotonic() + TTL_CAPACIDADES_DEGRADADAS
            return datos


def entorno_motor(store, con_clave: bool = True) -> dict[str, str]:
    """Entorno propio del hijo; se recalcula en cada arranque (la clave puede haber cambiado).

    `con_clave=False`: el canal de render no usa ElevenLabs. Así la clave no llega a ese proceso
    (I5) y cambiarla no lo reinicia ni mata un render en curso.
    """
    estado = config.STATE_DIR / "video"
    env = {
        "VIDEO_ENGINE_EMBEDDED": "1",
        "VIDEO_ROOT": str(config.VIDEO_ROOT),
        "VIDEO_STATE_DIR": str(estado / "estado"),
        "HYPERFRAMES_NO_TELEMETRY": "1",
        "DO_NOT_TRACK": "1",
    }
    d = config.VIDEO_ENGINE_DIR
    ffmpeg = d / "ffmpeg"
    if config.FROZEN:
        # Instalado: solo las piezas del bundle, siempre. Sin ellas el motor caería en un ffmpeg del
        # PATH (quizá GPL, con libx264).
        if not (d / "node" / "node.exe").is_file():
            raise MotorNoDisponible(MENSAJE_NO_INSTALADO)
        if not ((ffmpeg / "ffmpeg.exe").is_file() and (ffmpeg / "ffprobe.exe").is_file()):
            raise MotorNoDisponible(
                "A la instalación del motor de vídeo le falta ffmpeg: reinstala SEO Studio."
            )
        env["FFMPEG_DIR"] = str(ffmpeg)
    elif (ffmpeg / "ffmpeg.exe").exists():
        env["FFMPEG_DIR"] = str(ffmpeg)
    # Navegador: siempre la ruta fija y su manifiesto, nunca otro Chrome (I11/I13/I14). Si la carpeta
    # existe, tiene que verificar entera (manifiesto anclado, sin enlaces ni ficheros de más).
    carpeta = config.NAVEGADOR_DIR / config.NAVEGADOR_VERSION
    env["HYPERFRAMES_BROWSER_PATH"] = str(carpeta / config.NAVEGADOR_EXE)
    env["VIDEO_NAVEGADOR_MANIFIESTO"] = str(carpeta / config.NAVEGADOR_MANIFIESTO)
    try:
        navegador.comprobar_ancestros()
        if os.path.lexists(carpeta):
            navegador.verificar(carpeta)
    except navegador.NavegadorError as e:
        raise MotorNoDisponible(str(e)) from None
    if not config.FROZEN:
        # Solo desarrollo y E2E: nunca en el producto instalado (el motor, además, lo ignora fuera de VIDEO_E2E).
        # VIDEO_E2E: sin ella el motor integrado ignora la URL de pruebas. FFMPEG_DIR: el motor integrado
        # no mira el PATH; en desarrollo, si no hay ffmpeg en la carpeta del motor, vale el del entorno.
        # VIDEO_FORZAR_SIN_GPU: interruptor de pruebas del motor (apaga WebGPU); está en la huella.
        for nombre in ("VIDEO_PRUEBAS_TTS_URL", "ELEVENLABS_VOICE_ID", "VIDEO_E2E", "VIDEO_FORZAR_SIN_GPU"):
            if os.environ.get(nombre):
                env[nombre] = os.environ[nombre]
        if "FFMPEG_DIR" not in env and os.environ.get("FFMPEG_DIR"):
            env["FFMPEG_DIR"] = os.environ["FFMPEG_DIR"]
    clave = config.elevenlabs_api_key(store) if con_clave else None
    if clave:  # nunca una variable vacía: el motor la trataría como clave mala
        env["ELEVENLABS_API_KEY"] = clave
    return env
