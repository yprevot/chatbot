"""
Un vertical que no son coches: BARBERÍA.

El plan afirma desde la Fase 19 que el modelo de datos es genérico y que dar de
alta otro negocio no exige escribir Python. Nunca se había comprobado: todo el
catálogo, todos los alias y todas las pruebas eran de una agencia de coches, así
que la afirmación se sostenía sobre un único caso — el que se construyó mirando.

El experimento es deliberadamente estricto: `catalogo-test` corre LA MISMA
IMAGEN que el servicio real. Lo único que cambia es la base y cuatro variables
de vocabulario. Si hiciera falta tocar código para servir una barbería, estas
pruebas lo enseñarían.

Una barbería es el caso duro a propósito, no uno cómodo:
  · sus «items» son SERVICIOS, no objetos con stock — `existencias` se queda
    vacía y el catálogo tiene que funcionar igual;
  · y cada servicio dura lo suyo: un corte 30 min, unas mechas 150. Ahí es donde
    aparece la limitación F-c, y hay una prueba que la deja documentada en vez
    de disimularla.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import pytest

pytestmark = pytest.mark.agencia

CAT = os.getenv("CATALOGO_TEST_URL", "http://catalogo-test:8090")
CITAS = os.getenv("APPOINTMENTS_URL", "http://appointments-test:8091")


def _get(url, **params):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    return json.load(urllib.request.urlopen(url, timeout=30))


def _vivo(url):
    try:
        return _get(f"{url}/healthz").get("status") == "ok"
    except Exception:  # noqa: BLE001
        return False


barberia = pytest.mark.skipif(not _vivo(CAT),
                              reason="catalogo-test no está levantado")


# ── El catálogo sirve otro negocio sin tocar código ─────────────────────────

@barberia
def test_el_catalogo_sirve_servicios_y_no_solo_objetos():
    """
    Lo mínimo, y no es poco: la misma imagen que vende coches lista servicios de
    peluquería. Las columnas son las mismas (`categoria`, `nombre`); lo que
    cambia es qué significan.
    """
    d = _get(f"{CAT}/items", categoria="Cabello")
    nombres = {r["nombre"] for r in d["resultados"]}
    assert nombres >= {"Corte clásico", "Corte degradado"}, \
        f"el catálogo no devolvió los servicios de Cabello: {nombres}"


@barberia
def test_un_servicio_sin_existencias_esta_disponible():
    """
    Una barbería NO tiene unidades físicas: `existencias` está vacía a propósito.

    El esquema ya lo contemplaba —«un item SIN existencias se considera
    disponible si está activo: es el caso de los servicios»— pero eso era una
    intención escrita en un comentario. Aquí se comprueba.
    """
    d = _get(f"{CAT}/items", categoria="Color", nombre="Tinte completo")
    assert d["disponible"] is True, "un servicio sin stock debería estar disponible"
    assert d["resultados"], "no devolvió el servicio"


@barberia
def test_el_vocabulario_del_negocio_cambia_con_la_configuracion():
    """
    `VOC_ITEM=servicio` en vez de `vehículo`. La respuesta sugerida es la que lee
    el cliente, así que es donde se nota si el vocabulario de verdad es
    configuración y no texto incrustado.
    """
    d = _get(f"{CAT}/items", categoria="Barba", nombre="Afeitado clásico")
    sugerida = (d.get("respuesta_sugerida") or "").lower()
    assert sugerida, "no hay respuesta sugerida"
    for palabra_de_coches in ("vehículo", "vehículos", "modelo", "versión"):
        assert palabra_de_coches not in sugerida, (
            f"se coló vocabulario de la agencia de coches en una barbería: "
            f"{d['respuesta_sugerida']}")


@barberia
@pytest.mark.parametrize("escrito,esperado", [
    ("fade", "Corte degradado"),
    ("rapado", "Corte clásico"),
    ("tinte", "Tinte completo"),
    ("mechitas", "Mechas"),
])
def test_los_alias_funcionan_igual_en_otro_vertical(escrito, esperado):
    """
    El mecanismo de alias se construyó para «Tigan» → «Tiguan». Aquí resuelve
    «fade» → «Corte degradado» sin una línea de código nueva: solo filas.
    """
    d = _get(f"{CAT}/items", nombre=escrito)
    encontrados = {r["nombre"] for r in d.get("resultados", [])}
    sugerencia = (d.get("confirmar") or {}).get("sugerencia")
    assert esperado in encontrados or sugerencia == esperado, (
        f"'{escrito}' no llevó a '{esperado}': resultados={encontrados} "
        f"sugerencia={sugerencia}")


@barberia
def test_un_servicio_que_no_se_ofrece_devuelve_alternativas():
    """Igual que con un coche que no se vende: no dejar la conversación muerta."""
    d = _get(f"{CAT}/items", categoria="Manicura")
    assert d["resultados"] == []
    assert d.get("respuesta_sugerida") or d.get("opciones"), \
        "no ofreció alternativas ante un servicio inexistente"


# ── La limitación que este vertical destapa ─────────────────────────────────

@barberia
def test_cada_servicio_declara_su_duracion():
    """
    El catálogo SÍ guarda la duración por servicio: 30 min un corte, 150 unas
    mechas. El dato existe y es correcto.

    Es la mitad buena de F-c. La otra mitad, abajo.
    """
    d = _get(f"{CAT}/ficha", categoria="Color")
    duraciones = {r["nombre"]: r.get("duracion_min") for r in d["resultados"]}
    assert duraciones.get("Tinte completo") == 120, duraciones
    assert duraciones.get("Mechas") == 150, duraciones


@barberia
def test_fc_la_agenda_respeta_la_duracion_del_servicio():
    """
    F-c resuelto: `_huecos()` y `/citas` aceptan `duracion_min` por servicio y
    comprueban solape real de intervalos `[inicio, fin)`.

    Unas mechas (150 min en el catálogo) reparten el día en bloques de 150 min y,
    al agendarse, bloquean a ese profesional durante los 150 min completos frente
    a servicios cortos (30 min).
    """
    ficha = _get(f"{CAT}/ficha", categoria="Color")
    mechas = next(r["duracion_min"] for r in ficha["resultados"] if r["nombre"] == "Mechas")
    assert mechas == 150

    huecos = _get(f"{CITAS}/disponibilidad", dias=7, detalle="true",
                  duracion_min=mechas).get("huecos", [])
    assert len(huecos) >= 2, "hacen falta dos huecos para medir el paso"

    from datetime import datetime, timedelta
    mismo_dia = [
        (datetime.fromisoformat(h["inicio"]), datetime.fromisoformat(h["fin"]))
        for h in huecos
    ]
    par = next(
        ((a_ini, b_ini) for (a_ini, _), (b_ini, _) in zip(mismo_dia, mismo_dia[1:])
         if a_ini.date() == b_ini.date()),
        None,
    )
    assert par is not None, "no hubo dos huecos el mismo día para medir el paso"
    paso_min = abs((par[1] - par[0]).total_seconds()) / 60
    assert paso_min == mechas, (
        f"la agenda repartió en tramos de {paso_min:.0f} min en vez de {mechas}")

    # Además, reservar unas mechas de 150 min debe descontar capacidad en los
    # tramos intermedios (+60 min) cuando otro cliente pide un corte de 30 min.
    elegido = huecos[-1]["inicio"]
    dia_elegido = elegido[:10]
    intermedio = (datetime.fromisoformat(elegido) + timedelta(minutes=60)).strftime("%H:%M")
    antes = _get(f"{CITAS}/disponibilidad", desde=dia_elegido, dias=1,
                 hora=intermedio, duracion_min=30, detalle="true").get("huecos", [])
    req = urllib.request.Request(
        f"{CITAS}/citas",
        data=json.dumps({
            "nombre": "Prueba Duracion",
            "telefono": "5551239876",
            "inicio": elegido,
            "categoria": "Color",
            "servicio": "Mechas",
            "duracion_min": mechas,
            "session_id": "test-fc-duracion",
        }).encode(),
        headers={"Content-Type": "application/json", "Idempotency-Key": f"fc-{elegido}"},
        method="POST",
    )
    creada = json.load(urllib.request.urlopen(req, timeout=30))
    try:
        assert creada["duracion_min"] == mechas
        if antes:
            despues = _get(f"{CITAS}/disponibilidad", desde=dia_elegido, dias=1,
                           hora=intermedio, duracion_min=30, detalle="true").get("huecos", [])
            libres_antes = antes[0]["libres"]
            libres_despues = despues[0]["libres"] if despues else 0
            assert libres_despues == libres_antes - 1, (
                f"una cita de 150 min no bloqueó el tramo +60 min ({libres_antes} -> {libres_despues})")
    finally:
        req_del = urllib.request.Request(
            f"{CITAS}/citas/{creada['codigo']}/cancelar",
            data=json.dumps({"session_id": "test-fc-duracion", "motivo": "limpieza test"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req_del, timeout=30)
