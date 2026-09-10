"""El gateway de modelos: alias estables, aislamiento del orquestador y fallbacks."""
import pytest

pytestmark = pytest.mark.models

ALIAS = ["chat-default", "chat-fast", "chat-smart"]


def test_el_gateway_esta_vivo(gateway):
    assert gateway.get("/health/liveliness").status_code == 200


def test_publica_los_tres_alias_del_contrato(gateway):
    """El orquestador solo conoce estos tres nombres: no pueden desaparecer."""
    ids = {m["id"] for m in gateway.get("/v1/models").json()["data"]}
    faltan = set(ALIAS) - ids
    assert not faltan, f"el gateway dejo de publicar: {faltan}"


def test_sin_clave_no_se_pasa(gateway):
    import httpx
    with httpx.Client(base_url=str(gateway.base_url), timeout=30) as anon:
        assert anon.get("/v1/models").status_code == 401


@pytest.mark.slow
@pytest.mark.parametrize("alias", ALIAS)
def test_cada_alias_responde(gateway, alias):
    r = gateway.post("/v1/chat/completions", json={
        "model": alias,
        "messages": [{"role": "user", "content": "Responde solo: ok"}],
        "max_tokens": 10,
    })
    assert r.status_code == 200, f"{alias}: {r.text[:200]}"
    assert r.json()["choices"][0]["message"]["content"].strip()


@pytest.mark.slow
def test_la_respuesta_dice_que_modelo_contesto_de_verdad(gateway):
    """
    Es la unica senal de que un fallback se activo: en perfil cloud sin API key el
    gateway responde 200 igualmente, pero con el modelo local. Ver docs/RUNBOOK.md.
    """
    r = gateway.post("/v1/chat/completions", json={
        "model": "chat-default",
        "messages": [{"role": "user", "content": "di ok"}],
        "max_tokens": 5,
    })
    assert r.json().get("model"), "sin el campo 'model' un fallback pasa desapercibido"


def test_un_modelo_inexistente_no_devuelve_200(gateway):
    r = gateway.post("/v1/chat/completions", json={
        "model": "modelo-que-no-existe",
        "messages": [{"role": "user", "content": "hola"}],
        "max_tokens": 5,
    })
    assert r.status_code != 200
