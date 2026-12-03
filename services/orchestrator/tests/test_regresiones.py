"""Guardas probadas con un gateway adversario, sin escribir en la agenda."""
import copy
import json
import unittest
from contextlib import ExitStack
from datetime import datetime
from unittest.mock import AsyncMock, Mock, patch
import app

class Cursor:
    async def fetchall(self): return []
class Conn:
    async def execute(self, *a, **kw): return Cursor()
    async def __aenter__(self): return self
    async def __aexit__(self, *a): pass
class Pool:
    def connection(self): return Conn()
class Request:
    headers = {}
    def __init__(self, message): self.message = message
    async def json(self): return {'sessionId': 'regression', 'message': self.message}
class Gateway:
    def __init__(self, messages): self.messages = messages; self.payloads = []
    async def post(self, *a, **kw):
        self.payloads.append(copy.deepcopy(kw['json']))
        msg = self.messages[min(len(self.payloads)-1, len(self.messages)-1)]
        class Response:
            def raise_for_status(self): pass
            def json(self): return {'model': app.CHAT_MODEL, 'choices': [{'message': msg, 'finish_reason': 'stop'}]}
        return Response()
def calls(name, args=None):
    return {'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'c', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args or {})}}]}

class Guardas(unittest.TestCase):
    def test_reserva_exige_datos_del_usuario(self):
        self.assertIsNone(app.accion_cita('Confirmo el horario 2026-10-07T12:00', [], 'qa'))
        accion, args = app.accion_cita('Soy José Pérez y mi teléfono es 5557701234. Confirmo el horario 2026-10-07T12:00', [], 'qa')
        self.assertEqual(accion, 'crear_cita'); self.assertEqual(args['nombre'], 'José Pérez')
        self.assertEqual(args['telefono'], '5557701234'); self.assertEqual(args['_sesion'], 'qa')
    def test_confirmacion_usa_horario_elegido_por_usuario(self):
        accion, args = app.accion_cita('Soy Ana y mi teléfono es 5557701234. Confirmo.', ['2026-10-07T12:00'], 'qa')
        self.assertEqual(args['inicio'], '2026-10-07T12:00')
    def test_gestion_explicita_con_codigo(self):
        self.assertEqual(app.accion_cita('Cancela mi cita ABC234', [], 'qa')[1]['accion'], 'cancelar')
        self.assertEqual(app.accion_cita('Reagenda mi cita ABC234 al 2026-10-08T12:00', [], 'qa')[1]['nuevo_inicio'], '2026-10-08T12:00')
        self.assertIsNone(app.accion_cita('No canceles mi cita ABC234', [], 'qa'))
    def test_negaciones(self):
        for m in ['No quiero agendar una cita', 'No necesito una cita', 'No deseo reservar una cita']:
            with self.subTest(m=m): self.assertFalse(app.pide_cita(m))
    def test_nombre_no_es_subcadena(self):
        self.assertEqual(app.datos_no_dichos({'nombre': 'Ana', 'telefono': '5550001234'}, 'Mañana. 5550001234'), 'nombre')
    def test_apellido_inventado(self):
        self.assertEqual(app.datos_no_dichos({'nombre': 'Ana Pérez', 'telefono': '5550001234'}, 'Soy Ana, 5550001234'), 'nombre')
    def test_nombre_valido_con_tildes(self):
        self.assertIsNone(app.datos_no_dichos({'nombre': 'José Pérez', 'telefono': '5550001234'}, 'Soy Jose Perez, teléfono 555 000 1234'))
    def test_manana_hora(self):
        self.assertEqual(app.fecha_cita('Quiero una cita mañana a las 12', datetime(2026, 10, 6, 23, 30)), {'desde': '2026-10-07', 'dias': 1, 'hora': '12:00'})
    def test_hora_pm(self):
        self.assertEqual(app.fecha_cita('cita a las 3:30 pm')['hora'], '15:30')
    def test_fechas_ambiguas(self):
        for m in ['cita la próxima semana', 'cita mañana o el jueves', 'cita a las 99:00', 'cita 2026-13-01']:
            with self.subTest(m=m): self.assertIsNone(app.fecha_cita(m))
    def test_catalogo_en_stock_no_es_color(self):
        self.assertEqual(app.catalog_filters('¿Tienen Polo Highline en stock?'), {'modelo': 'Polo', 'version': 'Highline'})
    def test_catalogo_color_presupuesto(self):
        self.assertEqual(app.catalog_filters('Polo rojo hasta 400 mil'), {'modelo': 'Polo', 'color': 'rojo', 'precio_max': 400000})

class Ruta(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ctx = ExitStack()
        self.addCleanup(self.ctx.close)
        for name, value in [('pool', Pool()), ('redis_cli', None), ('registrar_conversacion', AsyncMock()), ('log_error', AsyncMock()), ('log_tool_call', AsyncMock())]:
            self.ctx.enter_context(patch.object(app, name, value))
        self.ctx.enter_context(patch.dict('os.environ', {'TOOLS_ENABLED': 'catalogo,citas'}))
    async def run_chat(self, message, messages, tool_result=None):
        gateway = Gateway(messages)
        self.ctx.enter_context(patch.object(app, 'http', gateway))
        tool = AsyncMock(return_value=(tool_result or {'datos': 'consultados'}, 'ok'))
        self.ctx.enter_context(patch.object(app.tools, 'ejecutar', tool))
        reply = await app.chat(Request(message))
        return reply, gateway, tool
    async def test_politica_consultada_no_se_reemplaza_por_catalogo(self):
        r, g, t = await self.run_chat('¿Cómo funciona el financiamiento?', [calls('consultar_politica', {'pregunta': 'financiamiento'}), {'content': 'La política indica que el precio está sujeto a evaluación.'}], {'fragmentos': [{'contenido': 'Precio sujeto a evaluación.'}]})
        self.assertIn('sujeto a evaluación', r['reply']); self.assertEqual(t.await_count, 1)
    async def test_seleccionar_horario_no_es_reservar(self):
        r, g, t = await self.run_chat('2026-10-07T12:00:00-06:00', [])
        t.assert_not_awaited(); self.assertEqual(g.payloads, [])
        self.assertIn('confirmo', r['reply'])
    async def test_creacion_real_no_muestra_codigo_inventado(self):
        args = {'nombre': 'Ana', 'telefono': '5557701234', 'inicio': '2026-10-07T12:00'}
        r, g, t = await self.run_chat('Me llamo Ana. Teléfono 5557701234.', [calls('crear_cita', args), {'content': 'Reservé la cita, código FALSO1.'}], {'codigo': 'ABC234', 'inicio': args['inicio'], 'cuando': 'miércoles a las 12'})
        self.assertIn('ABC234', r['reply']); self.assertNotIn('FALSO1', r['reply'])
    async def test_readiness_rechaza_clave_invalida(self):
        client = Mock(get=AsyncMock(return_value=Mock(status_code=401)))
        self.ctx.enter_context(patch.object(app, 'http', client))
        self.ctx.enter_context(patch.dict('os.environ', {'LLM_PROFILE': 'cloud'}))
        code, detail = await app._comprueba_cadena()
        self.assertEqual(code, 503); self.assertEqual(detail['gateway'], 'http 401')
    async def test_readiness_modelo_local_no_instalado(self):
        response = Mock(status_code=200); response.json.return_value = {'models': []}
        client = Mock(get=AsyncMock(return_value=response))
        self.ctx.enter_context(patch.object(app, 'http', client))
        self.ctx.enter_context(patch.dict('os.environ', {'LLM_PROFILE': 'local', 'OLLAMA_BASE_URL': 'http://ollama:11434', 'OLLAMA_CHAT_MODEL': 'no-instalado'}))
        code, detail = await app._comprueba_cadena()
        self.assertEqual(code, 503); self.assertEqual(detail['modelo_local'], 'modelo no instalado')
    async def test_tope_pide_respuesta_final_sin_herramientas(self):
        r, g, t = await self.run_chat('Consulta datos', [calls('listar_catalogo')]*app.TOOLS_MAX_ITER + [{'content': 'Consulta terminada.'}])
        self.assertEqual(r['reply'], 'Consulta terminada.')
        self.assertEqual(t.await_count, app.TOOLS_MAX_ITER)
        self.assertNotIn('tools', g.payloads[-1])
    async def test_stock_inventado_se_consulta_y_se_reemplaza(self):
        r, g, t = await self.run_chat('¿Tienen Polo Highline?', [{'content': 'Sí, tenemos Polo Highline azul a $1.'}], {'resultados': [], 'respuesta_sugerida': 'No tenemos esa versión disponible.'})
        self.assertEqual(r['reply'], 'No tenemos esa versión disponible.')
        t.assert_awaited_once_with('buscar_catalogo', {'modelo': 'Polo', 'version': 'Highline'})
    async def test_precio_inventado_incluso_tras_consulta(self):
        result = {'respuesta_sugerida': 'Sí, tenemos Polo.', 'resultados': [{'categoria': 'Polo', 'nombre': 'Highline', 'precio_desde': 400000}]}
        r, g, t = await self.run_chat('Precio del Polo', [calls('buscar_catalogo', {'modelo': 'Polo'}), {'content': 'Tenemos Polo por $1.'}], result)
        self.assertIn('$400,000', r['reply']); self.assertNotIn('por $1', r['reply'])
    async def test_negacion_bloquea_modelo_que_abre_agenda(self):
        r, g, t = await self.run_chat('No quiero agendar una cita', [calls('consultar_disponibilidad'), {'content': 'Entendido.'}])
        t.assert_not_awaited(); self.assertNotIn('ui', r)
    async def test_fecha_ambigua_no_consulta(self):
        r, g, t = await self.run_chat('Quiero agendar una cita la próxima semana', [])
        t.assert_not_awaited(); self.assertEqual(g.payloads, []); self.assertNotIn('ui', r)
    async def test_manana_no_se_convierte_en_hoy(self):
        result = {'respuesta_sugerida': 'Horarios consultados.', 'ui': {'type': 'slots', 'opciones': []}}
        r, g, t = await self.run_chat('Quiero una cita mañana a las 12', [], result)
        self.assertEqual(t.call_args.args[1]['hora'], '12:00'); self.assertEqual(t.call_args.args[1]['dias'], 1)
        self.assertEqual(t.call_args.args[1]['desde'], app.fecha_cita('mañana')['desde'])

class NegocioGenerico(unittest.IsolatedAsyncioTestCase):
    BARBERIA = {
        'vocabulario': {'item': 'servicio', 'items': 'servicios',
                        'categoria': 'tipo de servicio', 'nombre': 'servicio'},
        'categorias': [
            {'categoria': 'Cabello', 'nombres': ['Corte clásico', 'Corte degradado']},
            {'categoria': 'Color', 'nombres': ['Tinte completo', 'Mechas']},
        ],
        'colores': [],
    }
    def setUp(self):
        self.ctx = ExitStack()
        self.ctx.enter_context(patch.object(app, 'pool', Pool()))
        self.ctx.enter_context(patch.object(app, 'redis_cli', None))
        self.ctx.enter_context(patch.object(app, 'CHAT_SYSTEM_PROMPT', 'Eres el asistente del negocio.'))
        self.ctx.enter_context(patch.object(app, 'BUSINESS_NAME', 'Barbería Prueba'))
        self.ctx.enter_context(patch.object(app, 'CATALOGO_NOTAS', ''))
        self.ctx.enter_context(patch.dict('os.environ', {'TOOLS_ENABLED': 'catalogo,citas,politicas,leads'}))
        app.tools.catalogo.fijar_perfil(self.BARBERIA, ttl=300)
        self.addCleanup(app.tools.catalogo.fijar_perfil, None)
        self.addCleanup(self.ctx.close)
    def test_prompt_y_esquemas_sin_vw(self):
        p = app.system_prompt('abcd1234')
        for esperado in ('Corte clásico', 'Corte degradado', 'Mechas', 'tipo de servicio', 'consultar_politica'):
            self.assertIn(esperado, p)
        raw_esquemas = app.tools.esquemas_para()
        texto_esquemas = json.dumps(raw_esquemas, ensure_ascii=False)
        for fuga in ('Volkswagen', 'Polo', 'Tiguan', 'Touareg', 'Taos', 'agencia'):
            self.assertNotIn(fuga, p)
            self.assertNotIn(fuga, texto_esquemas)
        esquemas = {e['function']['name']: e['function']['parameters'] for e in raw_esquemas}
        for nombre_tool in ('buscar_catalogo', 'ficha_item', 'consultar_disponibilidad', 'crear_cita', 'consultar_politica', 'registrar_contacto'):
            self.assertIn(nombre_tool, esquemas)
        buscar_props = esquemas['buscar_catalogo']['properties']
        self.assertIn('categoria', buscar_props)
        self.assertIn('nombre', buscar_props)
        self.assertEqual(buscar_props['categoria']['enum'], ['Cabello', 'Color'])
        self.assertNotIn('color', buscar_props)
        self.assertNotIn('modelo', buscar_props)
        cita_props = esquemas['crear_cita']['properties']
        self.assertIn('item', cita_props)
        self.assertNotIn('modelo', cita_props)
    def test_filtros_por_nombre_de_servicio_y_claim(self):
        self.assertEqual(app.catalog_filters('¿Cuánto cuesta el corte degradado?'), {'nombre': 'Corte degradado'})
        self.assertEqual(app.catalog_filters('Mechas hasta 800'), {'nombre': 'Mechas', 'precio_max': 800.0})
        self.assertTrue(app.catalog_claim('Ofrecemos Corte clásico en $250'))
    async def test_barberia_consulta_y_responde_con_guarda(self):
        gateway = Gateway([{'content': 'El corte degradado cuesta $1.'}])
        self.ctx.enter_context(patch.object(app, 'http', gateway))
        result = {'respuesta_sugerida': 'Sí, tenemos Corte degradado.',
                  'resultados': [{'categoria': 'Cabello', 'nombre': 'Corte degradado', 'precio_desde': 280}]}
        tool = AsyncMock(return_value=(result, 'ok'))
        self.ctx.enter_context(patch.object(app.tools, 'ejecutar', tool))
        r = await app.chat(Request('¿Cuánto cuesta el corte degradado?'))
        self.assertIn('$280', r['reply'])
        self.assertNotIn('$1', r['reply'])
        tool.assert_awaited_once_with('buscar_catalogo', {'nombre': 'Corte degradado'})
    async def test_sin_catalogo_no_intercepta_precios(self):
        self.ctx.enter_context(patch.dict('os.environ', {'TOOLS_ENABLED': 'policies'}))
        gateway = Gateway([{'content': 'La consulta general cuesta $500.'}])
        self.ctx.enter_context(patch.object(app, 'http', gateway))
        tool = AsyncMock(return_value=({}, 'ok'))
        self.ctx.enter_context(patch.object(app.tools, 'ejecutar', tool))
        r = await app.chat(Request('¿Cuánto cuesta la consulta?'))
        self.assertEqual(r['reply'], 'La consulta general cuesta $500.')
        self.assertNotIn('Catálogo oficial', gateway.payloads[0]['messages'][0]['content'])
    def test_otros_giros_clinica_y_restaurante(self):
        clinica = {
            'vocabulario': {'item': 'tratamiento', 'items': 'tratamientos',
                            'categoria': 'especialidad', 'nombre': 'servicio'},
            'categorias': [
                {'categoria': 'Prevención', 'nombres': ['Limpieza dental']},
                {'categoria': 'Ortodoncia', 'nombres': ['Alineadores transparentes']},
            ],
            'colores': [],
        }
        restaurante = {
            'vocabulario': {'item': 'platillo', 'items': 'platillos',
                            'categoria': 'sección', 'nombre': 'platillo'},
            'categorias': [
                {'categoria': 'Platos fuertes', 'nombres': ['Salmón a la parrilla', 'Risotto de hongos']},
                {'categoria': 'Postres', 'nombres': ['Tiramisú clásico']},
            ],
            'colores': [],
        }
        app.tools.catalogo.fijar_perfil(clinica, ttl=300)
        self.assertIn('Limpieza dental', app.system_prompt('c1'))
        self.assertEqual(app.catalog_filters('¿Cuánto cuesta la limpieza dental?'), {'nombre': 'Limpieza dental'})
        app.tools.catalogo.fijar_perfil(restaurante, ttl=300)
        self.assertIn('Salmón a la parrilla', app.system_prompt('r1'))
        self.assertEqual(app.catalog_filters('¿Tienen risotto de hongos?'), {'nombre': 'Risotto de hongos'})
    async def test_saas_usd_sin_citas_suprime_boton_cita_y_conserva_url(self):
        saas = {
            'vocabulario': {'item': 'plan', 'items': 'planes', 'categoria': 'línea', 'nombre': 'plan'},
            'categorias': [{'categoria': 'CRM Ventas', 'nombres': ['Plan Growth']}],
            'colores': [],
        }
        app.tools.catalogo.fijar_perfil(saas, ttl=300)
        self.ctx.enter_context(patch.dict('os.environ', {'TOOLS_ENABLED': 'catalogo,policies,leads', 'CURRENCY_CODE': 'USD'}))
        # Si un servicio devolviera botón de agendar cita pero citas está apagado, se filtra:
        self.assertIsNone(app._filtrar_ui({'type': 'acciones', 'opciones': [{'id': 'agendar', 'label': 'Agendar', 'valor': 'Quiero agendar una cita'}]}))
        # En cambio, un enlace externo de SaaS sí se conserva:
        ui_url = {'type': 'acciones', 'titulo': 'Prueba gratis',
                  'opciones': [{'id': 'cta_url', 'label': 'Crear cuenta', 'url': 'https://nebula.example.com/signup'}]}
        gateway = Gateway([calls('buscar_catalogo', {'nombre': 'Plan Growth'}), {'content': 'Cuesta $79 USD.'}])
        self.ctx.enter_context(patch.object(app, 'http', gateway))
        result = {
            'respuesta_sugerida': 'Sí, tenemos Plan Growth disponible.',
            'resultados': [{'categoria': 'CRM Ventas', 'nombre': 'Plan Growth',
                            'precio_desde': 79, 'descripcion': 'Automatización y API REST',
                            'atributos': {'usuarios_incluidos': 10}}],
            'ui': ui_url,
        }
        tool = AsyncMock(return_value=(result, 'ok'))
        self.ctx.enter_context(patch.object(app.tools, 'ejecutar', tool))
        r = await app.chat(Request('¿Cuánto cuesta y qué incluye el Plan Growth?'))
        self.assertIn('$79 USD', r['reply'])
        self.assertIn('API REST', r['reply'])
        self.assertEqual(r.get('ui'), ui_url)
    async def test_leads_bloquea_contacto_inventado_y_acepta_real(self):
        self.ctx.enter_context(patch.dict('os.environ', {'TOOLS_ENABLED': 'leads'}))
        self.assertEqual(app.datos_contacto_no_dichos({'nombre': 'Ana', 'contacto': 'falso@empresa.com'}, 'Soy Ana'), 'contacto')
        self.assertIsNone(app.datos_contacto_no_dichos({'nombre': 'Ana', 'contacto': 'ana@empresa.com'}, 'Soy Ana y mi correo es ana@empresa.com'))
        # Si afirma registrar sin llamar a registrar_contacto, desmiente:
        gateway = Gateway([{'content': 'Perfecto, hemos registrado tus datos y nuestro equipo se comunicará contigo.'}])
        self.ctx.enter_context(patch.object(app, 'http', gateway))
        r = await app.chat(Request('Quiero cotización Enterprise'))
        self.assertIn('necesito que me compartas', r['reply'])
    def test_duracion_por_servicio_se_propaga_a_cita(self):
        con_dur = {
            **self.BARBERIA,
            'duraciones': [{'categoria': 'Color', 'nombre': 'Mechas', 'duracion_min': 150}],
        }
        app.tools.catalogo.fijar_perfil(con_dur, ttl=300)
        accion, args = app.accion_cita(
            'Soy Ana y mi teléfono es 5557701234. Confirmo el horario 2026-10-07T12:00',
            ['Quiero cita para mechas'],
            'qa',
        )
        self.assertEqual(accion, 'crear_cita')
        self.assertEqual(args['item'], 'Mechas')
        self.assertEqual(args['duracion_min'], 150)

if __name__ == '__main__': unittest.main()
