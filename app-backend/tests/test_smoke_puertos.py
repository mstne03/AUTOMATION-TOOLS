"""scripts/smoke_test.py con los puertos de la preview ocupados y al fallar (SEO-127)."""

import contextlib
import importlib.util
import io
import socket
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "smoke_test", Path(__file__).resolve().parents[1] / "scripts" / "smoke_test.py"
)
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)


def test_puerto_de_preview_ocupado_falla_antes_de_arrancar(monkeypatch, tmp_path):
    monkeypatch.setattr(smoke.subprocess, "Popen", lambda *a, **k: pytest.fail("arrancó el sidecar"))
    with socket.socket() as otro:
        with contextlib.suppress(OSError):  # si ya lo tiene un SEO Studio abierto, vale igual
            otro.bind(("127.0.0.1", smoke.config.PUERTOS_PREVIEW[0]))
            otro.listen()
        with pytest.raises(AssertionError, match="Cierra SEO Studio u otro programa"):
            smoke.arrancar_y_comprobar(tmp_path / "app-backend.exe", None, None, False)


def test_si_el_smoke_falla_vuelca_el_stderr_del_sidecar(monkeypatch, tmp_path, capsys):
    class Sidecar:
        stdout = io.BytesIO(b"")  # termina sin anunciar el puerto
        stderr = io.BytesIO(b"aviso del sidecar")

        def poll(self):
            return 1

        def kill(self):
            pass

        def wait(self, timeout):
            pass

    monkeypatch.setattr(smoke, "comprobar_puertos_libres", lambda: None)
    monkeypatch.setattr(smoke.subprocess, "Popen", lambda *a, **k: Sidecar())
    with pytest.raises(AssertionError, match="sin anunciar el puerto"):
        smoke.arrancar_y_comprobar(tmp_path / "app-backend.exe", None, None, False)
    assert "aviso del sidecar" in capsys.readouterr().err
