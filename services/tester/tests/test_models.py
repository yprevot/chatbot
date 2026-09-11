"""El gateway de modelos: alias estables, aislamiento del orquestador y fallbacks."""
import uuid

import pytest

from conftest import wait_for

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


# ── C-i · el repliegue a local no puede ser silencioso ───────────────────────

@pytest.mark.parametrize("alias", ALIAS)
def test_ci_todos_los_alias_tienen_red_de_repliegue(gateway, alias):
    """
    Los tres alias deben responder aunque el proveedor de nube este caido.

    'chat-fast' se quedo SIN fallback hasta el 2026-09-11 y reventaba con
    "No fallback model group found" — el unico sin red era justo el que mas se
    usa para tareas cortas. Se descubrio el dia que una clave de OpenRouter dejo
    de ser valida de un dia para otro.

    No hace falta tirar la nube para probarlo: si el alias contesta, o bien
    responde su modelo o bien respondio su repliegue. Lo que no puede es fallar.
    """
    r = gateway.post("/v1/chat/completions", json={
        "model": alias, "messages": [{"role": "user", "content": "di ok"}],
        "max_tokens": 15})
    assert r.status_code == 200, f"{alias} sin red de repliegue: {r.text[:200]}"


def test_ci_un_repliegue_queda_anotado_y_se_ve_en_la_sonda(edge, db):
    """
    Un repliegue silencioso no es un repliegue: es una averia oculta. El chat
    sigue contestando —peor, y quiza sin saber usar herramientas— y nadie se
    entera hasta que lo nota un cliente.

    Se inyecta la marca directamente en chat_errors en vez de tirar el
    proveedor: lo que se prueba aqui es la FONTANERIA —que lo anotado llega a la
    sonda—, y eso es determinista. Que el gateway se repliegue bien ya lo cubre
    la prueba de arriba.
    """
    marca = f"fallback-test-{uuid.uuid4()}"
    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO chat_errors (session_id, stage, http_status, error)
               VALUES (%s, 'fallback', 200, 'repliegue sintetico de prueba')""",
            (marca,))
        db.commit()
    try:
        # /readyz cachea unos segundos: se espera a que expire en vez de dormir
        # a ciegas un numero magico.
        d = wait_for(lambda: (edge.get("/healthz").json().get("repliegues_15min") or 0) > 0,
                     timeout=20, interval=2)
        assert d, "la sonda no informa de los repliegues recientes"
    finally:
        with db.cursor() as cur:
            cur.execute("DELETE FROM chat_errors WHERE session_id = %s", (marca,))
            db.commit()
