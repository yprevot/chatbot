"""El contrato publico de docs/API.md. Si esto cambia, hay que cambiar el widget."""
import pytest

pytestmark = pytest.mark.contract

CAMPOS = {"sessionId", "reply", "model", "finishReason", "truncated", "usage"}


@pytest.mark.slow
def test_respuesta_200_cumple_el_contrato(say, session_id):
    r = say(session_id, "Responde solo: ok")
    assert r.status_code == 200
    body = r.json()
    assert CAMPOS.issubset(body), f"faltan campos: {CAMPOS - set(body)}"
    assert body["sessionId"] == session_id
    assert body["reply"].strip()
    assert isinstance(body["truncated"], bool)
    assert {"promptTokens", "completionTokens"} <= set(body["usage"])


@pytest.mark.parametrize("payload,motivo", [
    ({}, "cuerpo vacio"),
    ({"sessionId": "x"}, "falta message"),
    ({"message": "hola"}, "falta sessionId"),
    ({"sessionId": "", "message": "hola"}, "sessionId vacio"),
    ({"sessionId": "x", "message": "   "}, "message solo espacios"),
    ({"sessionId": 123, "message": "hola"}, "sessionId no es string"),
    ({"sessionId": "x" * 300, "message": "hola"}, "sessionId demasiado largo"),
])
def test_peticiones_invalidas_dan_400_con_el_cuerpo_de_error(edge, payload, motivo):
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json",
                           "Origin": "http://localhost:8011"},
                  json=payload)
    assert r.status_code == 400, f"{motivo}: se esperaba 400, llego {r.status_code}"
    err = r.json().get("error", {})
    assert err.get("code") == "invalid_request"
    assert err.get("message"), "el error debe explicar que falta"


def test_json_malformado_no_revienta_el_orquestador(edge):
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json",
                           "Origin": "http://localhost:8011"},
                  content=b'{"sessionId": "x", "message": ')
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_request"


@pytest.mark.slow
def test_mensaje_largo_se_recorta_y_lo_avisa(say, session_id):
    r = say(session_id, "A" * 5000 + " responde: ok")
    assert r.status_code == 200
    assert r.json()["truncated"] is True, "un mensaje sobre el limite debe marcarse"
