"""
Bloque de la agencia (Fases 13-16).

Estas pruebas van contra los SERVICIOS DE DOMINIO directamente, no a traves del
modelo. Es deliberado: un 7B es no determinista y meterlo en medio convierte cada
prueba en un dado. Aqui se comprueba que la infraestructura es correcta; lo que el
modelo hace con ella se mide aparte (ver docs/PLAN.md, cierre del bloque).

Las de citas escriben de verdad, y lo hacen contra `appointments-test`, que tiene
su propia base: la agenda real no se toca. Lo vigila
`test_estas_pruebas_no_escriben_en_la_agenda_real`.
"""
import json
import os
import urllib.error
import urllib.request

import pytest

pytestmark = pytest.mark.agencia

CAT = os.getenv("CATALOGO_URL", "http://catalogo:8090")
CITAS = os.getenv("APPOINTMENTS_URL", "http://appointments:8091")
POL = os.getenv("POLICIES_URL", "http://policies:8092")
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


import urllib.parse  # noqa: E402


def _vivo(url) -> bool:
    try:
        return _get(f"{url}/healthz").get("status") == "ok"
    except Exception:  # noqa: BLE001
        return False


catalogo = pytest.mark.skipif(not _vivo(CAT), reason="catalogo no está levantado")
citas = pytest.mark.skipif(not _vivo(CITAS), reason="appointments no está levantado")
politicas = pytest.mark.skipif(not _vivo(POL), reason="policies no está levantado")


# ── Fase 14 · inventario y desambiguación semántica ──────────────────────────

@catalogo
def test_las_unidades_del_polo_son_las_pedidas():
    """5 / 2 / 7 son las cifras del cliente. Solo visibles con la bandera interna."""
    d = _get(f"{CAT}/items", categoria="Polo", incluir_conteo="true")
    por_version = {r["nombre"]: r["unidades_libres"] for r in d["resultados"]}
    assert por_version == {"Trendline": 5, "Comfortline": 2, "Highline": 7}


@catalogo
def test_la_respuesta_al_cliente_no_lleva_el_conteo():
    """
    Una agencia no dice "tengo 4 unidades", dice "tenemos disponibles". Si el número
    no está en la respuesta de la herramienta, el modelo no puede soltarlo — que es
    más fiable que pedírselo por prompt.
    """
    d = _get(f"{CAT}/items", categoria="Polo", nombre="Highline")
    assert d["disponible"] is True
    for r in d["resultados"]:
        assert "unidades_libres" not in r, "el conteo no debe salir sin incluir_conteo"
        assert r["disponible"] is True
    assert d["respuesta_sugerida"].lower().startswith("sí, tenemos")


@catalogo
@pytest.mark.parametrize("escrito,sugerencia", [
    ("Tigan", "Tiguan"), ("toureg", "Touareg"), ("taus", "Taos"), ("jeta", "Jetta"),
])
def test_un_modelo_mal_escrito_pide_confirmacion_en_vez_de_corregir_solo(escrito, sugerencia):
    """
    Corregir en silencio es lo que NO se quiere: Taos, Tiguan y Touareg son coches
    distintos y mandar a alguien a ver el que no era le cuesta el viaje.
    """
    d = _get(f"{CAT}/items", categoria=escrito)
    assert d.get("confirmar"), f"'{escrito}' debería pedir confirmación"
    assert d["confirmar"]["sugerencia"] == sugerencia
    assert d["confirmar"]["escrito"] == escrito
    assert d["resultados"] == [], "no debe buscar nada hasta que el usuario confirme"


@catalogo
@pytest.mark.parametrize("escrito,sugerencia", [
    ("rooj", "Rojo Kings"), ("rjo", "Rojo Kings"), ("azlu", "Azul Atlantic"),
    ("blaco", "Blanco Puro"),
])
def test_un_color_mal_escrito_sugiere_el_correcto(escrito, sugerencia):
    """Los trigramas no captan transposiciones: 'rooj' y 'rojo' no comparten ninguno."""
    d = _get(f"{CAT}/items", categoria="Tiguan", color=escrito)
    assert d.get("confirmar"), f"'{escrito}' debería sugerir un color"
    assert d["confirmar"]["sugerencia"] == sugerencia


@catalogo
def test_un_color_que_no_manejamos_pide_reformular():
    d = _get(f"{CAT}/items", categoria="Tiguan", color="fucsia")
    assert d["resultados"] == []
    assert "fucsia" in d.get("nota", "")


@catalogo
def test_confirmada_la_existencia_se_ofrece_la_cita():
    """
    Separar consultar de agendar, pero encadenarlos: cuando hay coche, el sistema
    pasa a la acción en vez de dejar la conversación muerta.
    """
    d = _get(f"{CAT}/items", categoria="Tiguan", nombre="Highline")
    ui = d.get("ui")
    assert ui and ui["type"] == "acciones"
    assert "cita" in ui["opciones"][0]["label"].lower()


@catalogo
@pytest.mark.parametrize("escrito", ["Touareg", "touareg", "TIGUAN", "Taos", "tiguán"])
def test_el_nombre_bien_escrito_pasa_sin_preguntar(escrito):
    """Solo la coincidencia exacta (ignorando mayúsculas y acentos) evita la pregunta."""
    d = _get(f"{CAT}/items", categoria=escrito)
    assert not d.get("confirmar"), f"'{escrito}' está bien escrito, no hay que preguntar"
    assert not d.get("ambiguo")


@catalogo
@pytest.mark.parametrize("centinela", ["null", "None", "undefined", "N/A", "-", "nan"])
def test_un_filtro_con_centinela_textual_se_ignora(centinela):
    """
    REGRESIÓN de un fallo real: el modelo mandó {"color": "null"} —la cadena, no el
    nulo de JSON— y el servicio buscó color LIKE '%null%'. Cero resultados, y el bot
    le dijo al cliente "no tenemos" teniendo cuatro unidades.

    No se puede confiar en lo que el modelo pone en los argumentos, igual que no se
    puede confiar en que respete el enum.
    """
    con = _get(f"{CAT}/items", categoria="Tiguan", nombre="Highline", color=centinela)
    sin = _get(f"{CAT}/items", categoria="Tiguan", nombre="Highline")
    assert con["resultados"] == sin["resultados"], \
        f"'{centinela}' se está tratando como un color de verdad"
    assert con["disponible"] is True


@catalogo
def test_un_filtro_sin_resultados_avisa_de_que_si_hay_stock():
    """
    "No hay en rojo" y "no tenemos ese coche" son cosas muy distintas y el modelo las
    confunde. El servicio tiene que decírselo explícitamente.
    """
    d = _get(f"{CAT}/items", categoria="Tiguan", nombre="Highline", color="rojo")
    assert d["resultados"] == []
    assert d.get("en_otros_colores"), "debería avisar de que sí hay en otros colores"
    assert "no lo tenemos ahora mismo" in d.get("respuesta_sugerida", "").lower()
    assert d.get("ui"), "también aquí hay que ofrecer la cita"


@catalogo
def test_un_modelo_que_no_vendemos_ofrece_los_que_si():
    """Decir "no" a secas deja la conversación muerta. Mejor ofrecer alternativas."""
    d = _get(f"{CAT}/items", categoria="Golf")
    assert d["resultados"] == []
    assert "Golf" in d.get("respuesta_sugerida", "")
    assert "Tiguan" in d.get("opciones", [])


@catalogo
@pytest.mark.parametrize("entrada", ["Ta", "tou", "tig"])
def test_ante_la_duda_se_pregunta_y_no_se_busca(entrada):
    """
    Lo que importa no es CÓMO pregunta —candidatos o sugerencia— sino que pregunte y
    que no devuelva resultados basados en una suposición.
    """
    d = _get(f"{CAT}/items", categoria=entrada)
    pregunta = d.get("ambiguo") or d.get("confirmar")
    assert pregunta, f"'{entrada}' debería provocar una pregunta, no una búsqueda"
    assert d["resultados"] == []


@catalogo
def test_la_ficha_trae_equipamiento_por_version():
    d = _get(f"{CAT}/ficha", categoria="Tiguan")
    assert len(d["resultados"]) == 3
    for r in d["resultados"]:
        assert r["descripcion"] and r["atributos"].get("motor")


# ── Fase 15 · citas ──────────────────────────────────────────────────────────

@citas
def test_estas_pruebas_no_escriben_en_la_agenda_real():
    """
    GUARDA DEL AISLAMIENTO (PENDIENTE.md §1.3). Si esta prueba falla, para: las
    demás de este bloque están a punto de ensuciar la agenda del personal.

    Las pruebas de citas agendan DE VERDAD, y no es pereza: el anti doble-booking
    vive en una restricción de exclusión de Postgres, no en el código, y contra un
    doble no se comprueba nada. Durante meses eso dejó "Cliente 3" e "Idem Test"
    entre las citas reales de la mañana siguiente.

    Limpiar al terminar no arreglaba esto —una prueba que revienta a mitad no
    limpia, y cancelar deja la fila igual—, así que el aislamiento es estructural:
    `appointments-test` corre con la credencial de otra base y no puede escribir
    en la real aunque quiera. Lo que se comprueba aquí es que las pruebas siguen
    apuntando ahí, porque un aislamiento que nadie verifica se deshace solo.
    """
    salud = _get(f"{CITAS}/healthz")
    base = salud.get("base", "")
    assert base, ("el servicio de citas no declara su base: es una imagen anterior "
                  "al aislamiento. Reconstruye con `make test`, que hace --build.")
    assert base.endswith("_test"), (
        f"las pruebas están apuntando a la base '{base}', que NO es de pruebas. "
        f"Revisa APPOINTMENTS_URL del servicio 'tester' en docker-compose.yml: "
        f"debe ser appointments-test, no appointments.")


@citas
def test_la_respuesta_al_modelo_no_lleva_la_lista_de_horarios():
    """
    REGRESIÓN: el modelo enumeraba los horarios en el texto y el widget los pintaba
    otra vez como botones. El usuario los veía dos veces. Si la lista no está en la
    respuesta, no puede duplicarla.
    """
    d = _get(f"{CITAS}/disponibilidad", dias=7)
    assert "huecos" not in d, "la lista no debe ir sin detalle=1"
    assert d["hay_huecos"] is True
    assert d["respuesta_sugerida"]
    assert d["ui"]["opciones"], "los horarios van solo en el payload del widget"


@citas
def test_las_opciones_traen_titulo_y_valores_utilizables():
    """El widget pinta el título encima y manda 'valor' al pulsar."""
    d = _get(f"{CITAS}/disponibilidad", dias=7)
    ui = d["ui"]
    assert ui.get("titulo")
    for o in ui["opciones"]:
        assert o["valor"].startswith("20"), "el valor debe ser una fecha ISO"


@citas
def test_hay_huecos_y_vienen_como_opciones_pulsables():
    d = _get(f"{CITAS}/disponibilidad", dias=7, detalle="true")
    assert d["huecos"], "sin huecos no se puede agendar nada"
    ui = d.get("ui")
    assert ui and ui["type"] == "slots" and ui["opciones"]
    for o in ui["opciones"]:
        assert o["label"] and o["valor"]


@citas
def test_no_se_ofrecen_huecos_en_el_pasado():
    from datetime import datetime
    d = _get(f"{CITAS}/disponibilidad", dias=7, detalle="true")
    for h in d["huecos"]:
        assert datetime.fromisoformat(h["inicio"]) > datetime.now().astimezone()


@citas
def test_agendar_en_el_pasado_se_rechaza():
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(f"{CITAS}/citas", {"nombre": "Test", "telefono": "5550000000",
                                 "inicio": "2020-01-01T10:00"})
    assert e.value.code == 400


@citas
def test_la_idempotencia_impide_una_segunda_cita():
    """El modelo puede reintentar; la persona no puede acabar con dos citas."""
    hueco = _get(f"{CITAS}/disponibilidad", dias=7, detalle="true")["huecos"][-1]["inicio"]
    clave = f"idem-test-{hueco}"
    cuerpo = {"nombre": "Idem Test", "telefono": "5559998888", "inicio": hueco,
              "session_id": "idem"}
    a = _post(f"{CITAS}/citas", cuerpo, {"Idempotency-Key": clave})
    b = _post(f"{CITAS}/citas", cuerpo, {"Idempotency-Key": clave})
    assert a["codigo"] == b["codigo"]
    assert b.get("repetida") is True


@citas
def test_el_codigo_de_otra_sesion_no_sirve():
    """
    Sin autenticación de usuario final (S12 de SECURITY.md), el código es lo único
    que impide cancelar la cita de otra persona.
    """
    hueco = _get(f"{CITAS}/disponibilidad", dias=7, detalle="true")["huecos"][-2]["inicio"]
    c = _post(f"{CITAS}/citas", {"nombre": "Dueño", "telefono": "5551110000",
                                 "inicio": hueco, "session_id": "sesion-A"},
              {"Idempotency-Key": f"otra-sesion-{hueco}"})
    with pytest.raises(urllib.error.HTTPError) as e:
        _post(f"{CITAS}/citas/{c['codigo']}/cancelar",
              {"session_id": "sesion-B", "motivo": "intento ajeno"})
    assert e.value.code == 403


@citas
def test_un_codigo_inexistente_da_404():
    with pytest.raises(urllib.error.HTTPError) as e:
        _get(f"{CITAS}/citas/ZZZZZZ")
    assert e.value.code == 404


# ── Fase 16 · políticas (RAG) ────────────────────────────────────────────────

@politicas
@pytest.mark.parametrize("pregunta,esperado", [
    ("¿cuánto dura la garantía?", "garantia.md"),
    ("¿cuál es el enganche mínimo?", "financiamiento.md"),
    ("¿cuánto tarda la entrega?", "entrega-y-devoluciones.md"),
])
def test_una_pregunta_cubierta_encuentra_su_documento(pregunta, esperado):
    d = _post(f"{POL}/buscar", {"pregunta": pregunta})
    assert d["fragmentos"], f"no encontró nada para: {pregunta}"
    assert esperado in {f["documento"] for f in d["fragmentos"]}


@politicas
def test_los_fragmentos_citan_su_fuente():
    """Hablando de garantías, una respuesta sin fuente es responsabilidad legal."""
    d = _post(f"{POL}/buscar", {"pregunta": "¿qué no cubre la garantía?"})
    for f in d["fragmentos"]:
        assert "→" in f["fuente"], "cada fragmento debe decir documento y sección"


@politicas
@pytest.mark.parametrize("pregunta", [
    "¿cuál es la capital de Australia?",
    "¿a qué hora juega el Real Madrid?",
    "receta de tacos al pastor",
])
def test_una_pregunta_de_otro_mundo_devuelve_vacio(pregunta):
    """
    El umbral filtra lo que está claramente fuera del dominio. Sin él, el vecino
    más cercano SIEMPRE existe y el bot redactaría una política inventada.
    """
    d = _post(f"{POL}/buscar", {"pregunta": pregunta})
    assert d["fragmentos"] == [], f"inventó respuesta para: {pregunta}"
    assert "no" in d.get("nota", "").lower()


# slow: el reranking (C-e) llama al modelo, asi que estas dependen de su
# juicio y NO son deterministas. Fuera de `make test-fast` y fuera del CI,
# donde el modelo es de 0,5B y su criterio no valdria nada.
@pytest.mark.slow
@politicas
@pytest.mark.parametrize("pregunta", [
    "¿venden bicicletas eléctricas?",
    "¿tienen seguro de vida para mascotas?",
    "¿tienen motos?",
])
def test_lo_que_suena_al_dominio_pero_no_esta_cubierto_se_rechaza(pregunta):
    """
    Era el LIMITE CONOCIDO del umbral, y desde el 2026-09-11 ya no lo es (C-e).

    «¿venden bicicletas eléctricas?» puntuaba 0,664 y pasaba el umbral de 0,65,
    asi que el bot recibia fragmentos de la garantia que no respondian nada. Un
    umbral de similitud no sabe decir «no lo se»: solo sabe decir «se parece».

    Ahora hay dos etapas — el embedding recoge ancho y un juez decide si el
    fragmento responde de verdad— y estas tres se rechazan.
    """
    d = _post(f"{POL}/buscar", {"pregunta": pregunta})
    assert d["fragmentos"] == [], (
        f"'{pregunta}' no está en el corpus y aun así devolvió "
        f"{len(d['fragmentos'])} fragmentos")


# slow: el reranking (C-e) llama al modelo, asi que estas dependen de su
# juicio y NO son deterministas. Fuera de `make test-fast` y fuera del CI,
# donde el modelo es de 0,5B y su criterio no valdria nada.
@pytest.mark.slow
@politicas
@pytest.mark.parametrize("pregunta", [
    "¿cuánto hay que dar de entrada?",      # enganche, dicho de otra forma
    "¿cuándo me llega el coche?",           # plazo de entrega
    "¿qué pasa si se rompe el motor?",      # garantía
    "¿cubre el granizo?",                   # garantía → qué no cubre
])
def test_una_pregunta_legitima_con_otras_palabras_si_encuentra(pregunta):
    """
    La otra cara de C-e, y la que mas duele en un negocio: el umbral de 0,65
    RECHAZABA preguntas cubiertas por no compartir vocabulario con la politica.
    «¿cuándo me llega el coche?» puntuaba 0,610 y el bot contestaba «no tengo esa
    información» a un cliente con una pregunta perfectamente normal.

    Un cliente rechazado cuesta mas que un fragmento de mas: pasa mas a menudo y
    se lleva una venta.
    """
    d = _post(f"{POL}/buscar", {"pregunta": pregunta})
    assert d["fragmentos"], (
        f"'{pregunta}' SÍ está cubierta por el corpus y no devolvió nada")


@politicas
def test_la_reingesta_es_idempotente():
    a = _post(f"{POL}/ingesta", {})
    b = _post(f"{POL}/ingesta", {})
    assert b["nuevos"] == 0
    assert b["total"] == a["total"]


# ── Fase 13 · aislamiento entre dominios ─────────────────────────────────────

@catalogo
@citas
def test_cada_dominio_solo_ve_su_base():
    """
    El punto del bloque: los tres servicios comparten contenedor de Postgres pero
    NO datos. Si el inventario pudiera leer las citas, la separación sería falsa.
    """
    import psycopg
    inv_url = os.environ["DATABASE_URL"]           # base del chat, no de la agencia
    assert "chatbot" in inv_url
    # El tester no tiene credenciales de la agencia: comprobarlo es, en sí, la prueba.
    with pytest.raises(Exception):
        psycopg.connect("postgresql://inv:mala@agencia-db:5432/citas", connect_timeout=5)


# ── C-f · intención mixta: pedir cita Y mencionar un coche ───────────────────
# Estas NO son `slow`: el atajo se resuelve en el servidor y no pasa por el
# modelo, asi que son deterministas. Ese es justo el punto de haberlo arreglado
# en el servidor y no en el prompt.

@citas
@pytest.mark.parametrize("mensaje", [
    "Quiero agendar una cita para ver el Tiguan",
    "quiero agendar una cita para ver un coche",
    "me gustaría agendar una cita",
    "¿puedo agendar una cita?",
    "Quisiera reservar una visita",
    "necesito una cita para verlo",
])
def test_cf_pedir_cita_abre_la_agenda_aunque_venga_envuelto(mensaje, edge, session_id):
    """
    ACCIONES_DIRECTAS era coincidencia EXACTA con UNA entrada: "quiero agendar
    una cita" se resolvia sola y "quiero agendar una cita para ver el Tiguan"
    —la misma intencion con cuatro palabras mas— caia al modelo, que se ponia a
    narrar y pedia nombre y telefono sin haber mirado la agenda.

    Medido: 0 aciertos de 5 con 2, 4, 6, 8, 12 y 16 herramientas. No era la
    curva de herramientas (C-d); era esto.
    """
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json", "Origin": ALLOWED},
                  json={"sessionId": session_id, "message": mensaje})
    if r.status_code == 429:
        pytest.skip("rate-limit")
    assert r.status_code == 200, r.text[:200]
    ui = r.json().get("ui") or {}
    assert ui.get("type") == "slots", (
        f"'{mensaje}' no abrió la agenda; respondió: {r.json().get('reply', '')[:120]}")
    assert ui.get("opciones"), "la agenda se abrió sin horarios"


@citas
@pytest.mark.parametrize("mensaje", [
    "¿qué necesito para agendar una cita?",
    "¿cuánto cuesta una cita?",
    "¿qué documentos hace falta llevar a la cita?",
])
def test_cf_preguntar_por_la_cita_no_abre_la_agenda(mensaje, edge, session_id):
    """
    La otra mitad, y la que un detector goloso se salta: quien PREGUNTA por el
    procedimiento quiere una explicación. Abrirle la agenda de golpe es tan
    brusco como no abrírsela a quien sí la pide.
    """
    r = edge.post("/api/chat",
                  headers={"Content-Type": "application/json", "Origin": ALLOWED},
                  json={"sessionId": session_id, "message": mensaje})
    if r.status_code == 429:
        pytest.skip("rate-limit")
    assert r.status_code == 200, r.text[:200]
    ui = r.json().get("ui") or {}
    assert ui.get("type") != "slots", f"'{mensaje}' abrió la agenda sin que se pidiera"
