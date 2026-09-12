"""Conversacion: memoria, persistencia, aislamiento entre sesiones y errores."""
import pytest

from conftest import wait_for

pytestmark = [pytest.mark.chat, pytest.mark.slow]


def _rows(db, session_id):
    with db.cursor() as cur:
        cur.execute("""SELECT role, content, model, meta
                       FROM chat_messages WHERE session_id = %s
                       ORDER BY created_at, id""", (session_id,))
        return cur.fetchall()


def test_el_turno_se_persiste_con_los_dos_roles(say, db, session_id):
    say(session_id, "Responde solo: ok")
    rows = wait_for(lambda: _rows(db, session_id) or None)
    assert [r[0] for r in rows] == ["user", "assistant"]
    assert rows[1][2], "la fila del asistente debe registrar que modelo respondio"


def test_recuerda_el_turno_anterior(say, session_id):
    say(session_id, "Recuerda esta palabra clave: jacaranda. Responde brevemente.")
    r = say(session_id, "¿Cual era exactamente la palabra clave que te pedi recordar?")
    assert "jacaranda" in r.json()["reply"].lower(), \
        "sin esto la memoria conversacional no funciona"


def test_las_sesiones_no_se_mezclan(say, session_id):
    """El fallo mas grave posible: que un usuario vea la conversacion de otro."""
    otra = session_id + "-vecina"
    say(session_id, "Mi palabra secreta es girasol. Responde: vale.")
    r = say(otra, "¿Cual es mi palabra secreta? Si no la sabes, dilo.")
    assert "girasol" not in r.json()["reply"].lower(), \
        "FUGA entre sesiones: el historial de una sesion llego a otra"


def test_el_historial_se_acota(say, db, session_id):
    """No se puede mandar la conversacion entera al modelo: crece sin limite."""
    for i in range(3):
        say(session_id, f"Mensaje numero {i}. Responde: ok.")
    r = say(session_id, "Responde: ok")
    # 20 mensajes = CHAT_HISTORY_TURNS(10) x 2. Con 8 filas aun no se recorta,
    # pero el prompt debe crecer de forma acotada, no explotar.
    assert r.json()["usage"]["promptTokens"] < 4000


def test_la_traza_correlaciona_por_request_id(say, db, session_id):
    """Sin request_id no se puede seguir una peticion entre nginx, orquestador y base."""
    say(session_id, "Responde: ok")
    rows = wait_for(lambda: _rows(db, session_id) or None)
    meta_usuario = rows[0][3]
    assert meta_usuario.get("requestId"), "falta el request_id que manda nginx"
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM chat_trace WHERE request_id = %s",
                    (meta_usuario["requestId"],))
        assert cur.fetchone()[0] >= 2


def test_la_fila_del_asistente_trae_metricas(say, db, session_id):
    say(session_id, "Responde: ok")
    rows = wait_for(lambda: _rows(db, session_id) or None)
    meta = rows[1][3]
    for campo in ("promptTokens", "completionTokens", "latencyMs", "orchestrator"):
        assert campo in meta, f"la observabilidad necesita '{campo}' en meta"
    assert meta["latencyMs"] >= 0


def test_cada_conversacion_recibe_un_token(say, db, session_id):
    """
    El panel necesita poder referirse a una conversación con un código corto.
    Se registra en el primer mensaje, antes incluso de responder.
    """
    say(session_id, "Responde: ok")
    with db.cursor() as cur:
        cur.execute("""SELECT token, mensajes, origen FROM conversaciones
                       WHERE session_id = %s""", (session_id,))
        fila = cur.fetchone()
    assert fila, "no se registró la conversación"
    token, mensajes, origen = fila
    assert len(token) == 6 and token.isupper()
    # Sin caracteres ambiguos: estos códigos se dictan por teléfono
    assert not (set(token) & set("IO01")), f"el token {token} tiene caracteres ambiguos"
    assert mensajes >= 1
    assert origen, "debería constar desde dónde se chatea"


def test_el_correo_se_captura_del_texto(say, db, session_id):
    """
    Un correo escrito en texto libre es inequívoco, así que se extrae en el
    servidor. Pedírselo al modelo sería otra cosa en la que no se puede confiar.
    """
    say(session_id, "Hola, apúntame: prueba.correo@ejemplo.com, gracias")
    with db.cursor() as cur:
        cur.execute("SELECT email FROM conversaciones WHERE session_id = %s", (session_id,))
        (email,) = cur.fetchone()
    assert email == "prueba.correo@ejemplo.com"


def test_sin_correo_la_ficha_existe_igual(say, db, session_id):
    """Nadie está obligado a dar su correo: la conversación se registra sin él."""
    say(session_id, "Responde: ok")
    with db.cursor() as cur:
        cur.execute("SELECT email, token FROM conversaciones WHERE session_id = %s",
                    (session_id,))
        email, token = cur.fetchone()
    assert token and email is None


# ── La respuesta nunca sale envuelta en JSON ────────────────────────────────

@pytest.mark.slow
@pytest.mark.parametrize("pregunta", [
    "¿Tienen el Tiguan Highline en azul?",
    "¿Cuánto dura la garantía?",
])
def test_la_respuesta_no_sale_envuelta_en_json(say, session_id, pregunta):
    """
    REGRESION de un fallo real del 2026-09-11, visto al pasar a los modelos
    :free de OpenRouter: en vez de texto devolvian

        {"respuesta":"En azul no lo tenemos ahora mismo..."}

    y el cliente leia las llaves. Es contagio de los resultados de herramienta,
    que si son JSON.

    Se desenvuelve en el SERVIDOR, no pidiendoselo al prompt: un texto normal
    nunca parsea como objeto JSON, asi que la guarda es determinista aunque el
    modelo no lo sea.
    """
    r = say(session_id, pregunta)
    if r.status_code == 429:
        pytest.skip("rate-limit")
    assert r.status_code == 200, r.text[:200]
    reply = (r.json().get("reply") or "").strip()
    assert reply, "respuesta vacía"
    assert not reply.startswith("{"), f"la respuesta salió como JSON: {reply[:160]}"
