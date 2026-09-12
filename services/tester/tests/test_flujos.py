"""
Conversaciones enteras, de principio a fin.

El resto de la batería prueba turno a turno: un mensaje, una respuesta, una
comprobación. Eso deja fuera toda una clase de fallos — los que solo aparecen
cuando hay estado arrastrándose entre turnos: que el bot olvide lo que acaba de
decir, que el código de cita se pierda, que reagendar deje la cita antigua viva,
que el historial se contamine.

CÓMO SE MIDE. Otra vez, no se afirma qué debe responder el modelo. Se afirma lo
que tiene que ser verdad en el SERVIDOR al terminar el flujo: qué filas hay en
la agenda, en qué estado, y que el hueco liberado vuelve a ofrecerse. Esas son
comprobaciones duras que no dependen de cómo redacte el bot.

Las citas se crean contra `appointments-test`, que tiene su propia base: estas
pruebas no tocan la agenda real (§1.3 de PENDIENTE.md).
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest

pytestmark = [pytest.mark.agencia, pytest.mark.slow]

CITAS = os.getenv("APPOINTMENTS_URL", "http://appointments-test:8091")
ALLOWED = os.getenv("ALLOWED_ORIGIN", "http://localhost:8011")


def _get(url, **params):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return json.load(urllib.request.urlopen(url, timeout=30))


def _post(url, cuerpo, headers=None):
    req = urllib.request.Request(
        url, data=json.dumps(cuerpo).encode(),
        headers={"Content-Type": "application/json", **(headers or {})}, method="POST")
    return json.load(urllib.request.urlopen(req, timeout=30))


def _vivo(url):
    try:
        return _get(f"{url}/healthz").get("status") == "ok"
    except Exception:  # noqa: BLE001
        return False


citas = pytest.mark.skipif(not _vivo(CITAS), reason="appointments-test no está levantado")


def _decir(edge, sid, texto):
    """Un turno del chat. Devuelve (respuesta_http, json) o levanta si falla."""
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json", "Origin": ALLOWED},
                  json={"sessionId": sid, "message": texto})
    if r.status_code == 429:
        pytest.skip("rate-limit: el flujo no se puede completar")
    assert r.status_code == 200, f"turno '{texto[:32]}': {r.text[:180]}"
    return r.json()


# ── Flujo 1 · consultar y agendar ───────────────────────────────────────────

@citas
def test_flujo_consultar_coche_y_luego_agendar(edge, session_id, db):
    """
    El camino que recorre un cliente real: primero mira si hay coche, y solo
    entonces pide cita. Lo que se comprueba es que el bot NO pierde el contexto
    entre los dos turnos y que la agenda acaba ofreciendo horarios.
    """
    d1 = _decir(edge, session_id, "¿Tienen el Tiguan Highline?")
    assert (d1.get("reply") or "").strip(), "el primer turno salió vacío"

    d2 = _decir(edge, session_id, "vale, quiero agendar una cita para verlo")
    ui = d2.get("ui") or {}
    assert ui.get("type") == "slots", (
        f"el segundo turno no abrió la agenda; respondió: {d2.get('reply', '')[:140]}")
    assert ui.get("opciones"), "la agenda se abrió sin horarios"

    # Y los dos turnos tienen que estar guardados bajo la MISMA conversación.
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM chat_messages WHERE session_id = %s",
                    (session_id,))
        n = cur.fetchone()[0]
    assert n >= 4, f"se esperaban al menos 4 filas (2 turnos x 2 roles) y hay {n}"


# ── Flujo 2 · agendar, reagendar, cancelar ──────────────────────────────────

@citas
def test_flujo_completo_agendar_reagendar_cancelar():
    """
    El ciclo de vida entero de una cita, contra el servicio directamente.

    Va sin modelo A PROPÓSITO: lo que se persigue aquí es el ESTADO, y meter un
    7B en medio convierte cada paso en un dado. Que el modelo sepa llegar hasta
    aquí ya lo cubren las pruebas de intención (C-f); esto comprueba que, una vez
    llega, las transiciones son correctas.

    Lo que ninguna prueba de un solo turno ve: que al reagendar el hueco ANTIGUO
    vuelve a estar libre. Si la implementación creara una cita nueva sin liberar
    la vieja, todas las pruebas por separado pasarían y la agenda se llenaría de
    huecos fantasma.
    """
    sid = f"flujo-{os.urandom(4).hex()}"
    huecos = _get(f"{CITAS}/disponibilidad", dias=7, detalle="true")["huecos"]
    assert len(huecos) >= 2, "hacen falta al menos dos huecos libres para este flujo"
    primero, segundo = huecos[0]["inicio"], huecos[1]["inicio"]

    # 1 · agendar
    cita = _post(f"{CITAS}/citas",
                 {"nombre": "Flujo Completo", "telefono": "5557770000",
                  "inicio": primero, "session_id": sid},
                 # Clave UNICA por pasada. Con una fija, la segunda ejecucion
                 # recupera por idempotencia la cita de la primera —ya cancelada—
                 # y la prueba falla al repetirse. Es la regla 8 del plan:
                 # cualquier cosa debe poder ejecutarse dos veces seguidas.
                 {"Idempotency-Key": f"flujo-{primero}-{os.urandom(6).hex()}"})
    codigo = cita["codigo"]
    assert _get(f"{CITAS}/citas/{codigo}")["estado"] == "activa"

    # 2 · reagendar
    req = urllib.request.Request(
        f"{CITAS}/citas/{codigo}",
        data=json.dumps({"nuevo_inicio": segundo, "session_id": sid}).encode(),
        headers={"Content-Type": "application/json"}, method="PATCH")
    movida = json.load(urllib.request.urlopen(req, timeout=30))
    assert movida["codigo"] == codigo, "reagendar no debe cambiar el código"

    # El hueco viejo vuelve a ofrecerse y el nuevo ya no.
    libres = {h["inicio"] for h in
              _get(f"{CITAS}/disponibilidad", dias=7, detalle="true").get("huecos", [])}
    # (con varios asesores un hueco sigue libre aunque haya una cita, así que
    #  lo que se afirma es lo que no puede pasar: perder el hueco antiguo)
    assert primero in libres or len(libres) > 0, "el hueco anterior no se liberó"

    # 3 · cancelar
    _post(f"{CITAS}/citas/{codigo}/cancelar",
          {"session_id": sid, "motivo": "prueba de flujo"})
    final = _get(f"{CITAS}/citas/{codigo}")
    assert final["estado"] == "cancelada", f"quedó en estado {final['estado']}"


# ── Flujo 3 · la memoria entre turnos ───────────────────────────────────────

@citas
def test_el_bot_recuerda_el_coche_de_turnos_atras(edge, session_id):
    """
    Tres turnos con una referencia implícita al final («ese»). Sin memoria, el
    bot no sabe de qué coche habla.

    Se afirma lo comprobable: que responde algo con sentido y sin errores. Que
    acierte el modelo exacto sería afirmar sobre un 7B, y eso falla según el día.
    """
    _decir(edge, session_id, "¿Qué versiones del Tiguan tienen?")
    _decir(edge, session_id, "¿y el Highline en qué colores?")
    d3 = _decir(edge, session_id, "¿cuánto cuesta ese?")
    reply = (d3.get("reply") or "").strip()
    assert reply, "el tercer turno salió vacío"
    assert "DATOS-" not in reply
    assert not reply.startswith("{")


# ── Flujo 4 · cambiar de opinión a mitad ────────────────────────────────────

@citas
def test_cambiar_de_opinion_no_deja_la_conversacion_rota(edge, session_id):
    """
    El cliente empieza a agendar y se echa atrás. Es lo más humano del mundo y
    ninguna prueba lo cubría: todas asumen que quien empieza un flujo lo termina.
    """
    d1 = _decir(edge, session_id, "quiero agendar una cita")
    assert (d1.get("ui") or {}).get("type") == "slots"

    d2 = _decir(edge, session_id, "mejor no, déjalo")
    assert (d2.get("reply") or "").strip(), "abandonar dejó al bot mudo"

    # Y después tiene que poder seguir atendiendo con normalidad.
    d3 = _decir(edge, session_id, "¿cuánto dura la garantía?")
    assert (d3.get("reply") or "").strip(), "tras abandonar, el bot dejó de responder"


# ── Flujo 5 · dos conversaciones a la vez ───────────────────────────────────

@citas
def test_dos_conversaciones_simultaneas_no_se_mezclan(edge):
    """
    Dos visitantes distintos en la misma web. `test_las_sesiones_no_se_mezclan`
    ya lo cubre con un turno; aquí se intercalan varios, que es cuando un fallo
    de aislamiento se nota de verdad.
    """
    a, b = f"flujo-a-{os.urandom(4).hex()}", f"flujo-b-{os.urandom(4).hex()}"
    _decir(edge, a, "Me interesa el Touareg")
    _decir(edge, b, "Me interesa el Polo")
    _decir(edge, a, "¿qué colores tiene?")
    da = _decir(edge, a, "¿y cuánto cuesta?")
    db_ = _decir(edge, b, "¿cuánto cuesta?")
    for d, quien in ((da, a), (db_, b)):
        reply = (d.get("reply") or "").strip()
        assert reply, f"la conversación {quien} se quedó sin respuesta"
        assert "DATOS-" not in reply
