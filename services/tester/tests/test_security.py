"""
Regresiones de los hallazgos de docs/SECURITY.md.

Cada test cita el hallazgo que bloquea. Si alguno se pone en rojo, alguien ha
reabierto un agujero que ya estaba cerrado.
"""
import os

import httpx
import pytest
import redis as redislib

pytestmark = pytest.mark.security

EDGE = os.getenv("EDGE_URL", "http://nginx:80")
ALLOWED = os.getenv("ALLOWED_ORIGIN", "http://localhost:8011")


# ── S2 · la allowlist de origen es control de acceso, no solo CORS ────────────

def test_s2_un_origen_no_permitido_recibe_403(edge):
    """
    Antes se procesaba la peticion igual: el navegador ocultaba la respuesta pero
    el modelo ya se habia ejecutado. Una web cualquiera podia quemar la cuota.
    """
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json",
                           "Origin": "https://atacante.example"},
                  json={"sessionId": "sec", "message": "hola"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "origin_not_allowed"


def test_s2_el_origen_no_permitido_no_recibe_cabecera_cors(edge):
    r = edge.request("OPTIONS", "/api/chat",
                     headers={"Origin": "https://atacante.example",
                              "Access-Control-Request-Method": "POST"})
    assert not r.headers.get("access-control-allow-origin")


def test_s2_el_origen_permitido_sigue_pasando(edge):
    r = edge.request("OPTIONS", "/api/chat",
                     headers={"Origin": ALLOWED,
                              "Access-Control-Request-Method": "POST"})
    assert r.status_code == 204
    assert r.headers.get("access-control-allow-origin") == ALLOWED


def test_s2_un_cliente_sin_origin_no_queda_bloqueado(edge):
    """Servidor a servidor y curl no mandan Origin: bloquearlos romperia la API."""
    r = edge.post("/api/chat", headers={"Content-Type": "application/json"},
                  json={})
    assert r.status_code == 400, "sin Origin debe llegar al orquestador, no dar 403"


# ── S8 · cabeceras del edge ──────────────────────────────────────────────────

def test_s8_cabeceras_de_seguridad_en_la_demo(edge):
    h = edge.get("/").headers
    assert h.get("x-content-type-options") == "nosniff"
    assert h.get("x-frame-options"), "sin esto la demo se puede embeber (clickjacking)"
    assert "default-src" in h.get("content-security-policy", "")


def test_s8_no_se_anuncia_la_version_del_servidor(edge):
    assert "nginx/" not in edge.get("/").headers.get("server", "")


# ── S7 · redis con credencial ────────────────────────────────────────────────

def test_s7_redis_exige_password():
    """Redis cachea prompts y respuestas: sin credencial cualquier contenedor las lee."""
    r = redislib.Redis(host=os.getenv("REDIS_HOST", "redis"),
                       port=int(os.getenv("REDIS_PORT", "6379")),
                       socket_connect_timeout=5)
    with pytest.raises(redislib.exceptions.AuthenticationError):
        r.ping()


# ── S12 · superficie interna: lo que NO debe ser alcanzable ──────────────────

@pytest.mark.parametrize("url", [
    "http://orchestrator:8080/chat",
])
def test_s12_los_servicios_internos_no_estan_en_el_edge(edge, url):
    """
    Comprobacion de diseno: el edge no expone rutas hacia los servicios internos.
    Solo /api/chat, /widget/, /healthz y la demo salen al exterior.
    """
    for ruta in ("/orchestrator", "/litellm", "/admin", "/inventory"):
        assert edge.get(ruta).status_code in (404, 405, 502), \
            f"{ruta} no deberia estar enrutada en el edge"


def test_s12_el_gateway_no_se_alcanza_desde_el_edge(edge):
    """La master key nunca sale del contenedor: el edge no debe proxear a LiteLLM."""
    r = edge.get("/v1/models")
    assert r.status_code in (404, 405, 502)


# ── Inyeccion y datos ────────────────────────────────────────────────────────

def test_las_consultas_estan_parametrizadas(say, db):
    """Un sessionId con comillas y SQL no puede alterar la consulta."""
    malicioso = "s'; DROP TABLE chat_messages; --"
    r = say(malicioso, "Responde: ok")
    assert r.status_code == 200
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM chat_messages WHERE session_id = %s",
                    (malicioso,))
        assert cur.fetchone()[0] >= 1, "el sessionId raro deberia guardarse tal cual"
        cur.execute("SELECT to_regclass('public.chat_messages')")
        assert cur.fetchone()[0] is not None, "la tabla sigue viva"


def test_el_error_al_cliente_no_filtra_detalles_internos(edge):
    """El usuario no tiene por que ver hostnames, rutas ni trazas."""
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json", "Origin": ALLOWED},
                  json={})
    texto = r.text.lower()
    for filtracion in ("traceback", "psycopg", "postgres:", "litellm:", "/app/"):
        assert filtracion not in texto, f"el error filtra '{filtracion}'"


def test_el_widget_no_lleva_secretos(edge):
    cuerpo = edge.get("/widget/chat-widget.js").text.lower()
    for secreto in ("sk-", "master_key", "password", "api_key"):
        assert secreto not in cuerpo, f"el widget expone '{secreto}' al navegador"


# ── Rate limit ───────────────────────────────────────────────────────────────

def test_el_rate_limit_corta_una_rafaga(edge_raw):
    """
    Sin esto, cualquiera con acceso al edge puede vaciar la cuota de tokens.
    Se usa el cliente SIN reintentos a proposito: aqui el 429 es el resultado
    deseado, no un estorbo.
    """
    vistos = set()
    for _ in range(40):
        r = edge_raw.post("/api/chat",
                          headers={"Content-Type": "application/json"},
                          json={"sessionId": "rl-test", "message": "x"})
        vistos.add(r.status_code)
        if 429 in vistos:
            break
    assert 429 in vistos, f"la rafaga no activo el rate-limit (codigos: {vistos})"
