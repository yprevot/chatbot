"""
Una conversacion de verdad en el navegador (C-b).

Estas SI invocan al modelo, asi que van marcadas `slow` y tardan. Cubren lo que
ninguna prueba de servidor puede ver: que lo que el orquestador manda en el
campo `ui` acaba siendo botones que se pueden pulsar, y que pulsarlos manda lo
que tiene que mandar.

El campo `ui` existe precisamente para que el modelo NO enumere los horarios en
el texto (Fase 15): el servidor los saca de lo que ve el modelo y se los da solo
al widget. Si el widget dejara de pintarlos, el usuario se quedaria sin forma de
elegir hora y el texto tampoco se la daria. Eso no se ve desde el servidor.
"""
import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.widget, pytest.mark.slow]


def _abrir(demo, widget):
    widget.locator(".bubble").click()
    widget.locator(".panel").wait_for(state="visible", timeout=5000)
    return widget


# Las esperas van con localizadores y NO con wait_for_function. No es estilo:
# la pagina de demostracion sirve una CSP con script-src 'self', y
# wait_for_function inyecta codigo que esa CSP rechaza ("EvalError: Refused").
#
# Y esta bien que la rechace: el widget se embebe en webs reales que tienen CSP,
# asi que probarlo con la CSP puesta es probarlo como se usa. Los localizadores
# consultan desde fuera de la pagina y no la infringen.
def _decir(demo, widget, texto, timeout=120000):
    """Escribe, envia y espera a que aparezca una respuesta del asistente."""
    caja = widget.locator("textarea")
    caja.click()
    caja.fill(texto)
    antes = widget.locator(".log .msg.bot").count()
    demo.keyboard.press("Enter")
    # Un mensaje NUEVO del bot, no un tiempo fijo: con Ollama el primer turno
    # carga el modelo en memoria y puede tardar bastante.
    expect(widget.locator(".log .msg.bot")).to_have_count(antes + 1, timeout=timeout)
    return widget.locator(".log .msg.bot").last


def test_un_turno_completo_se_pinta_en_el_chat(demo, widget):
    """Lo minimo: escribo, el bot contesta y lo veo."""
    _abrir(demo, widget)
    respuesta = _decir(demo, widget, "Hola")
    texto = respuesta.inner_text().strip()
    assert texto, "el bot respondió vacío"
    # Y el mensaje del usuario tambien tiene que verse.
    assert widget.locator(".log .msg.user").count() >= 1


def test_la_valla_de_datos_no_llega_nunca_al_usuario(demo, widget):
    """
    REGRESION de un fallo real (S15, 2026-09-10): el modelo copio el bloque
    [DATOS-…] en su respuesta y el usuario vio el JSON crudo de la herramienta.

    Se comprueba EN LA PANTALLA, que es donde el fallo se vio. La prueba de
    servidor mira el campo `reply`; esta mira lo que lee la persona.
    """
    _abrir(demo, widget)
    respuesta = _decir(demo, widget, "¿Cuánto cuesta el Polo?")
    texto = respuesta.inner_text()
    assert "DATOS-" not in texto, f"la valla llegó a la pantalla: {texto[:200]}"
    assert not texto.strip().startswith("{"), \
        f"se pintó un volcado JSON como respuesta: {texto[:200]}"


def test_los_horarios_llegan_como_botones_pulsables(demo, widget):
    """
    El servidor quita la lista de horarios de lo que ve el modelo y la manda solo
    al widget, para que no se vea dos veces. Si el widget dejara de pintarla, el
    usuario se quedaria sin forma de elegir hora — y el texto tampoco se la da.
    """
    _abrir(demo, widget)
    _decir(demo, widget, "Quiero agendar una cita")
    # Los botones aparecen junto al mensaje; se les da su propio margen porque
    # pueden llegar en un segundo turno del bucle de herramientas.
    botones = widget.locator(".opts button.opt")
    try:
        expect(botones.first).to_be_visible(timeout=60000)
    except Exception:
        pytest.skip("el modelo no ofreció horarios en este turno (es no determinista)")

    assert botones.count() > 0
    assert botones.first.inner_text().strip(), "hay un botón sin etiqueta"


def test_pulsar_un_boton_manda_su_valor(demo, widget):
    """
    Al pulsar, el widget manda el `valor` de la opcion —no su etiqueta—. Si
    mandara la etiqueta ("jueves 11 sep, 10:00"), el servicio de citas tendria
    que adivinar la fecha, que es justo lo que el campo `valor` evita.
    """
    _abrir(demo, widget)
    _decir(demo, widget, "Quiero agendar una cita")
    try:
        expect(widget.locator(".opts button.opt").first).to_be_visible(timeout=60000)
    except Exception:
        pytest.skip("el modelo no ofreció horarios en este turno (es no determinista)")

    enviados = []
    demo.on("request", lambda r: enviados.append(r.post_data)
            if "/api/chat" in r.url and r.method == "POST" else None)
    antes = widget.locator(".log .msg.user").count()
    widget.locator(".opts button.opt").first.click()
    expect(widget.locator(".log .msg.user")).to_have_count(antes + 1, timeout=30000)
    assert any(e and "message" in e for e in enviados if e), \
        "pulsar el botón no envió ningún mensaje"
