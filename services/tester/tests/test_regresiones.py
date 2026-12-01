"""Regresiones deterministas contra servicios reales."""
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import httpx
import pytest

@pytest.mark.agencia
def test_cita_manana_a_las_12(say, session_id):
    manana = (datetime.now(ZoneInfo('America/Mexico_City')) + timedelta(days=1)).date().isoformat()
    r = say(session_id, 'Quiero agendar una cita mañana a las 12')
    assert r.status_code == 200, r.text
    d = r.json()
    for op in (d.get('ui') or {}).get('opciones', []):
        assert op['valor'].startswith(manana + 'T12:00'), op
    assert d['model'] == 'directo'

@pytest.mark.agencia
def test_fecha_ambigua_no_abre_agenda(say, session_id):
    r = say(session_id, 'Quiero agendar una cita la próxima semana')
    assert r.status_code == 200
    assert 'ui' not in r.json()
    assert r.json()['model'] == 'directo'

@pytest.mark.agencia
def test_disponibilidad_hora_invalida():
    with httpx.Client() as c:
        r = c.get(os.getenv('APPOINTMENTS_URL', 'http://appointments-test:8091') + '/disponibilidad', params={'hora': '99:00'})
    assert r.status_code == 400
