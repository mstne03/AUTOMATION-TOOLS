"""Clave de ElevenLabs (BYOK): guardado en el almacén y validación contra /v1/voices (MockTransport)."""

import httpx
import pytest

from app_backend.main import create_app

TOKEN = "token-de-prueba"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _handler(request: httpx.Request) -> httpx.Response:
    assert request.url == "https://api.elevenlabs.io/v1/voices"
    if request.headers.get("xi-api-key") == "xi-buena":
        return httpx.Response(200, json={"voices": []})
    if request.headers.get("xi-api-key") == "xi-restringida":
        return httpx.Response(401, json={"detail": {"status": "missing_permissions", "message": "falta voices_read para xi-restringida"}})
    if request.headers.get("xi-api-key") == "xi-corta":
        return httpx.Response(400, json={"detail": {"status": "invalid_api_key_length", "message": "API key must be exactly 51 characters"}})
    return httpx.Response(401, json={"detail": {"status": "invalid_api_key"}})


def _sin_red(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("sin red", request=request)


def _estado(codigo: int):
    return lambda request: httpx.Response(codigo)


async def _cliente(tmp_path, fake_anthropic, handler):
    app = create_app(
        TOKEN,
        client_factory=fake_anthropic([]).factory,
        jobs_path=tmp_path / "jobs.sqlite",
        kb_auto_update=False,
        conversaciones_dir=tmp_path / "conversaciones",
        elevenlabs_transport=httpx.MockTransport(handler),
    )
    return app


@pytest.fixture
def make_client(tmp_path, fake_anthropic):
    async def _make(handler=_handler):
        return await _cliente(tmp_path, fake_anthropic, handler)

    return _make


async def _con(app):
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as c,
    ):
        yield c


@pytest.fixture
async def client(make_client):
    async for c in _con(await make_client()):
        yield c


async def _guardar_y_borrar(client, fallar_a_medias: bool = False) -> None:
    from app_backend import config
    from app_backend.main import yt_auth

    try:
        r = await client.put("/settings", json={"elevenlabs_api_key": "xi-buena"}, headers=AUTH)
        assert r.json()["has_elevenlabs_key"] is True
        assert "xi-buena" not in r.text
        assert not fallar_a_medias, "fallo simulado con la clave guardada"
        r = await client.put("/settings", json={"elevenlabs_api_key": ""}, headers=AUTH)
        assert r.json()["has_elevenlabs_key"] is False
        assert yt_auth.store.get(config.ELEVENLABS_KEY) is None
    finally:
        # SEO-118: si una aserción de arriba falla, la clave no se queda en el almacén para el test siguiente.
        if yt_auth.store.get(config.ELEVENLABS_KEY) is not None:
            yt_auth.store.delete(config.ELEVENLABS_KEY)


async def test_guardar_y_borrar_clave_elevenlabs(client):
    await _guardar_y_borrar(client)


async def test_guardar_y_borrar_que_falla_a_medias_no_deja_la_clave(client):
    """SEO-118: el borrado va en `finally`; sin él, la clave de prueba quedaría en el almacén al fallar el test."""
    from app_backend import config
    from app_backend.main import yt_auth

    with pytest.raises(AssertionError, match="fallo simulado"):
        await _guardar_y_borrar(client, fallar_a_medias=True)
    assert yt_auth.store.get(config.ELEVENLABS_KEY) is None


async def test_validar_clave_elevenlabs_buena(client):
    r = await client.post("/settings/validate-elevenlabs-key", json={"api_key": "xi-buena"}, headers=AUTH)
    assert r.json() == {"valida": True, "detalle": None}


async def test_validar_clave_elevenlabs_guardada(client):
    await client.put("/settings", json={"elevenlabs_api_key": "xi-buena"}, headers=AUTH)
    try:
        r = await client.post("/settings/validate-elevenlabs-key", json={}, headers=AUTH)
        assert r.json() == {"valida": True, "detalle": None}
    finally:
        await client.put("/settings", json={"elevenlabs_api_key": ""}, headers=AUTH)


async def test_clave_pegada_con_espacios_se_recorta(client):
    # Al copiar la clave del panel de ElevenLabs suele venir un salto de línea detrás.
    r = await client.post("/settings/validate-elevenlabs-key", json={"api_key": " xi-buena\n"}, headers=AUTH)
    assert r.json()["valida"] is True
    try:
        await client.put("/settings", json={"elevenlabs_api_key": "xi-buena\r\n"}, headers=AUTH)
        r = await client.post("/settings/validate-elevenlabs-key", json={}, headers=AUTH)
        assert r.json()["valida"] is True
    finally:
        await client.put("/settings", json={"elevenlabs_api_key": ""}, headers=AUTH)


async def test_validar_clave_elevenlabs_mala(client):
    r = await client.post("/settings/validate-elevenlabs-key", json={"api_key": "xi-mala"}, headers=AUTH)
    assert r.json() == {"valida": False, "detalle": "ElevenLabs no reconoce esta clave."}
    assert "xi-mala" not in r.text


async def test_validar_sin_clave_400(client, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    assert (await client.post("/settings/validate-elevenlabs-key", json={}, headers=AUTH)).status_code == 400


async def test_sin_conexion_502(make_client):
    async for c in _con(await make_client(_sin_red)):
        r = await c.post("/settings/validate-elevenlabs-key", json={"api_key": "xi-secreta"}, headers=AUTH)
        assert r.status_code == 502 and "ElevenLabs" in r.json()["detail"]
        assert "xi-secreta" not in r.text


async def test_otro_estado_502(make_client):
    async for c in _con(await make_client(_estado(500))):
        r = await c.post("/settings/validate-elevenlabs-key", json={"api_key": "xi"}, headers=AUTH)
        assert r.status_code == 502
        assert r.json()["detail"] == "ElevenLabs respondió con un error (500)."


@pytest.mark.parametrize(
    ("clave", "pista"),
    [("xi-restringida", "permisos"), ("xi-corta", "completa")],
)
async def test_clave_restringida_o_incompleta_dice_por_que(client, clave, pista):
    """Prueba con la app instalada (T21): una clave real salía como «no reconoce» o como un 502 con «(400)»."""
    r = await client.post("/settings/validate-elevenlabs-key", json={"api_key": clave}, headers=AUTH)
    assert r.status_code == 200
    assert r.json()["valida"] is False and pista in r.json()["detalle"]
    assert clave not in r.text
