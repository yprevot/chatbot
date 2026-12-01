"""El recorrido del widget usa el chat real y la agenda de pruebas."""
import os
import re
import uuid
import httpx
import pytest

pytestmark = pytest.mark.agencia
CHAT = os.environ['ORCHESTRATOR_TEST_URL']
CITAS = os.environ['APPOINTMENTS_URL']

def test_reservar_reagendar_cancelar_desde_chat():
    sid = 'regresion-reserva-' + str(uuid.uuid4())
    codigo = None
    with httpx.Client(timeout=180) as c:
        def say(texto):
            r = c.post(CHAT + '/chat', json={'sessionId': sid, 'message': texto})
            assert r.status_code == 200, r.text
            return r.json()
        try:
            opciones = say('Quiero agendar una cita')['ui']['opciones']
            primero, segundo = opciones[-2]['valor'], opciones[-1]['valor']
            # El botón manda el ISO, todavía sin nombre ni teléfono: no reserva.
            elegido = say(primero)
            assert 'confirmo' in elegido['reply']
            cita = say('Soy Cliente QA y mi teléfono es 5557701234. Confirmo.')
            m = re.search(r'código es ([A-Z2-9]{6})', cita['reply'])
            assert m, cita
            codigo = m[1]
            datos = c.get(f'{CITAS}/citas/{codigo}', params={'session_id': sid}).json()
            assert datos['estado'] == 'activa'
            assert datos['inicio'].startswith(primero[:16])
            assert datos['nombre'] == 'Cliente QA'
            # Un reintento no crea otra cita ni cambia su código.
            assert codigo in say('Soy Cliente QA y mi teléfono es 5557701234. Confirmo.')['reply']
            movida = say(f'Reagenda mi cita {codigo} al horario {segundo}')
            assert codigo in movida['reply']
            datos = c.get(f'{CITAS}/citas/{codigo}', params={'session_id': sid}).json()
            assert datos['inicio'].startswith(segundo[:16])
            say(f'Cancela mi cita {codigo}')
            datos = c.get(f'{CITAS}/citas/{codigo}', params={'session_id': sid}).json()
            assert datos['estado'] == 'cancelada'
        finally:
            if codigo:
                c.post(f'{CITAS}/citas/{codigo}/cancelar', json={'session_id': sid, 'motivo': 'limpieza de regresión'})
