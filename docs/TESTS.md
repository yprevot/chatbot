# Banco de pruebas

154 pruebas en un contenedor que **solo se levanta cuando se pide**. Corren contra el
stack real —modelo incluido—, no contra dobles: lo que se quiere saber es si el sistema
funciona, no si los mocks concuerdan.

Lo que escribe de verdad —la agenda— lo hace contra **su propia base**: ver
«El aislamiento de la agenda» más abajo.

```bash
make test              # todo (~60 s)
make test-widget       # el widget en un navegador real (Chromium; ~2 GB la 1ª vez)
make test ARGS="-m agencia"   # solo inventario, citas y políticas
make test-fast         # sin las que invocan al modelo (~15 s)
make test-security     # solo las regresiones de docs/SECURITY.md
make test ARGS="-m chat -v"          # filtrar por marca
make test ARGS="tests/test_chat.py::test_las_sesiones_no_se_mezclan"
```

---

## Por qué un contenedor y no un script

El contenedor vive en el perfil `test` de Compose, así que `make up` no lo arranca y no
consume nada en reposo. `make test` lo construye, lo corre y lo destruye (`run --rm`).

Corre **dentro de `chatnet`**, y eso no es un detalle: le permite ver los servicios por
su nombre (`nginx`, `litellm`, `postgres`, `redis`) y comprobar cosas que desde el host
no se ven —como que el orquestador no está publicado, o que Redis exige contraseña—.
Un script en el host solo ve lo que ya está expuesto, que es justo la mitad interesante
del problema.

Además fija las versiones de `pytest`, `httpx` y `psycopg`: la batería da el mismo
resultado en cualquier máquina, sin depender de lo que tenga instalado quien la corre.

Corre como usuario sin privilegios (uid 10002) y con `cap_drop: [ALL]`, igual que el
resto del stack.

## Relación con `smoke-test.sh`

No se solapan, se complementan:

| | `make smoke` | `make test` |
|---|---|---|
| Dónde | En el host | En un contenedor de la red interna |
| Para qué | ¿Está el stack en pie? | ¿Se comporta bien, incluidos los bordes? |
| Cuándo | Tras `bootstrap`, tras cada cambio de perfil | Antes de dar un cambio por bueno |
| Alcance | 17 comprobaciones del camino feliz | 154 pruebas, con casos límite, dominio y seguridad |

`smoke-test.sh` sigue siendo el que usa `bootstrap.sh`, porque no necesita construir
nada y responde en 40 segundos desde cero.

## Las dos decisiones de diseño que importan

**Backoff ante el 429.** El edge limita a 20 peticiones/minuto por IP y toda la batería
sale de la misma IP, así que las pruebas se estorbaban entre ellas. La salida fácil
—subir el límite mientras se testea— habría falseado justo lo que se quiere proteger.
El cliente de pruebas reintenta con espera, como haría un cliente real. La prueba del
rate-limit usa un cliente **sin** reintentos, porque ahí el 429 es el resultado deseado.

**Una sesión nueva por prueba.** El `session_id` sale de un UUID por test. Sin eso las
pruebas se contaminan entre sí a través de la memoria conversacional y empiezan a fallar
según el orden en que corran.

## El aislamiento de la agenda

Las pruebas de citas **agendan de verdad**, y no por pereza: el anti doble-booking vive
en una restricción de exclusión de Postgres, no en el código, y contra un doble no se
comprueba absolutamente nada.

Durante meses eso significó dejar citas ficticias —`Cliente 3`, `Idem Test`— en la
agenda que el personal abre cada mañana. Se corrigió el 2026-09-10 dándoles su propia
base:

```
tester ──HTTP──> appointments-test ──> citas_test   (rol citas_test)
                 appointments      ──> citas        (rol citas)      ← intacta
```

**Por qué una base y no limpiar al terminar.** Una prueba que revienta a mitad no limpia,
y cancelar deja la fila en la tabla igualmente. Borrar por SQL tampoco valía: el banco de
pruebas **no** tiene credenciales de la agencia, y eso es deliberado —
`test_cada_dominio_solo_ve_su_base` existe precisamente para comprobarlo—.

Así el aislamiento no depende de que nadie se olvide: el rol `citas_test` no tiene
`CONNECT` sobre `citas`. Aunque una prueba quisiera escribir en la agenda real, Postgres
se lo impide.

`scripts/agencia-test-db.sh` crea esa base y es idempotente; `make test` lo ejecuta
siempre, porque `initdb` solo corre con el volumen vacío y un stack ya levantado se
quedaría sin ella sin enterarse.

El contenedor `appointments-test` **queda levantado** después de la batería: Compose
arranca las dependencias de `run --rm` pero no las para. Es inofensivo —perfil `test`,
384 MB de tope, y `make up` no lo toca— y ahorra el arranque en la siguiente pasada. Para
quitarlo: `docker compose --env-file .env stop appointments-test`.

Lo vigila `test_estas_pruebas_no_escriben_en_la_agenda_real`, que pregunta a
`/healthz` sobre qué base trabaja el servicio y falla si no es una de pruebas. **Si esa
prueba falla, para**: las demás del bloque están a punto de ensuciar la agenda real.

---

## Qué se prueba y por qué

### `test_app.py` — el stack está en pie · marca `smoke`

| Prueba | Qué protege |
|---|---|
| `test_healthz_responde_ok` | El edge vive |
| `test_la_demo_sirve_html` | La ruta raíz llega al `demo-site` |
| `test_el_widget_se_sirve_como_javascript` | `Content-Type` correcto; un `text/plain` rompe el `<script>` |
| `test_el_widget_es_cacheable` | Sin `Cache-Control` cada visita se descarga 25 KB otra vez |
| `test_metodo_no_permitido` | `GET /api/chat` → 405 |
| `test_cuerpo_demasiado_grande_se_rechaza_en_el_edge` | 413 **en el edge**: un cuerpo de 40 KB no debe llegar al orquestador |
| `test_ruta_inexistente` | No hay rutas colgando |

El test del tamaño del widget (< 80 KB) es un canario: si alguien mete una dependencia
en un widget que presume de no tenerlas, se entera aquí.

### `test_contract.py` — el contrato de `docs/API.md` · marca `contract`

Es el fichero más importante: **el widget y cualquier sitio anfitrión dependen de esto**.
Si cambia, hay que cambiarlos a la vez (regla 7 del plan).

| Prueba | Qué protege |
|---|---|
| `test_respuesta_200_cumple_el_contrato` | Los 6 campos, sus tipos y que `reply` no venga vacío |
| `test_peticiones_invalidas_dan_400_...` | **7 casos**: cuerpo vacío, falta `message`, falta `sessionId`, `sessionId` vacío, `message` solo espacios, `sessionId` no-string, `sessionId` de 300 caracteres |
| `test_mensaje_largo_se_recorta_y_lo_avisa` | `truncated: true` en vez de un error |

Los siete casos inválidos están parametrizados a propósito: el que encontró el fallo real
fue el del JSON malformado, que es el que nadie prueba a mano.

### `test_chat.py` — conversación y memoria · marcas `chat`, `slow`

| Prueba | Qué protege |
|---|---|
| `test_el_turno_se_persiste_con_los_dos_roles` | Se guardan `user` y `assistant`, y el modelo que respondió |
| `test_recuerda_el_turno_anterior` | La memoria conversacional funciona de verdad |
| **`test_las_sesiones_no_se_mezclan`** | **El fallo más grave posible: que un usuario vea la conversación de otro** |
| `test_el_historial_se_acota` | El prompt no crece sin límite conforme avanza la conversación |
| `test_la_traza_correlaciona_por_request_id` | Sin `request_id` no se puede seguir una petición entre capas |
| `test_la_fila_del_asistente_trae_metricas` | `promptTokens`, `completionTokens`, `latencyMs`, `orchestrator` |

El de fuga entre sesiones abre una segunda sesión y pregunta por el secreto de la
primera. Es barato de escribir y el día que alguien "optimice" la consulta del historial
quitando el `WHERE session_id`, salta.

### `test_models.py` — el gateway · marca `models`

| Prueba | Qué protege |
|---|---|
| `test_el_gateway_esta_vivo` | LiteLLM responde |
| `test_publica_los_tres_alias_del_contrato` | `chat-default`, `chat-fast` y `chat-smart` no pueden desaparecer: es lo único que conocen los orquestadores |
| `test_sin_clave_no_se_pasa` | Sin master key → 401 |
| `test_cada_alias_responde` | Los tres alias devuelven texto (parametrizado) |
| `test_la_respuesta_dice_que_modelo_contesto_de_verdad` | El campo `model` es la única señal de que saltó un fallback |
| `test_un_modelo_inexistente_no_devuelve_200` | Un alias mal escrito falla en vez de caer en algo raro |

El del campo `model` existe por un caso concreto documentado en el RUNBOOK: en perfil
`cloud` **sin** API key, el gateway responde `200` igualmente porque el `fallback` lo
desvía al modelo local. El código HTTP no distingue "nube funcionando" de "nube caída al
local"; el campo `model`, sí.

### `test_security.py` — regresiones de `docs/SECURITY.md` · marca `security`

Cada prueba cita el hallazgo que bloquea.

| Prueba | Hallazgo |
|---|---|
| `test_s2_un_origen_no_permitido_recibe_403` | S2 |
| `test_s2_el_origen_no_permitido_no_recibe_cabecera_cors` | S2 |
| `test_s2_el_origen_permitido_sigue_pasando` | S2 (que el arreglo no rompa el caso legítimo) |
| `test_s2_un_cliente_sin_origin_no_queda_bloqueado` | S2 (que no rompa curl ni servidor-a-servidor) |
| `test_s8_cabeceras_de_seguridad_en_la_demo` | S8 |
| `test_s8_no_se_anuncia_la_version_del_servidor` | Fingerprinting |
| `test_s7_redis_exige_password` | S7 |
| `test_s12_los_servicios_internos_no_estan_en_el_edge` | Superficie del edge |
| `test_s12_el_gateway_no_se_alcanza_desde_el_edge` | La master key no sale del contenedor |
| `test_las_consultas_estan_parametrizadas` | Inyección SQL vía `sessionId` |
| `test_el_error_al_cliente_no_filtra_detalles_internos` | Fuga de trazas, hostnames y rutas |
| `test_el_widget_no_lleva_secretos` | Ninguna clave en el bundle |
| `test_el_rate_limit_corta_una_rafaga` | Abuso de cuota |

Dos de ellas comprueban que el arreglo **no rompió el caso legítimo**. Un arreglo de
seguridad que rompe el uso normal se acaba revirtiendo, así que conviene fijarlo.

El de inyección manda `s'; DROP TABLE chat_messages; --` como `sessionId` y luego
comprueba dos cosas: que el valor se guardó tal cual y que la tabla sigue viva.

---

## Resultados

```
$ make test
144 passed in 51.20s
```

Tras esa pasada, la agenda real sigue en **0 citas** y las 2 que crean las pruebas están
en `citas_test`, que es exactamente lo que se quería.

Mientras convivieron los dos orquestadores (Fase 11), **la misma batería pasaba con
ambos**, que fue la mejor prueba de que la abstracción era real y no un apaño: ninguna
prueba sabía cuál estaba detrás. Desde la Fase 17 solo queda el servicio propio.

## Qué NO cubre

Con honestidad, para que nadie se confíe:

- ~~**Nada de navegador.**~~ Desde el 2026-09-11 hay 18 pruebas con Playwright sobre
  Chromium real (`make test-widget`, servicio `browser`, perfil propio porque la imagen
  pesa ~2 GB). Cubren Shadow DOM, accesibilidad, teclado, `localStorage` y los botones
  de acción, **con la CSP del sitio puesta** — tanto, que las esperas tuvieron que
  reescribirse con localizadores: `wait_for_function` inyecta código y la CSP lo
  rechaza, que es exactamente lo que debe hacer.
  Lo que sigue sin probarse en navegador es el **panel de administración**.
- **Streaming SSE.** No está activo en ningún orquestador (Fase 8).
- **El escenario `cloud`.** No hay API key en este `.env`; solo se verifica que el
  mecanismo de cambio funciona.
- **Calidad de las respuestas.** Se comprueba que el modelo contesta, no que conteste
  bien. Eso es evaluación de LLM y es otro problema.
- **Carga y concurrencia.** El rate-limit se prueba con una ráfaga; no hay pruebas de
  carga sostenida ni de conversaciones simultáneas.
- **`restore.sh`.** El backup se genera en las pruebas manuales, pero la restauración no
  está automatizada.

## Añadir una prueba

Los ficheros van por área (`app`, `contract`, `chat`, `models`, `security`) y las marcas
están declaradas en `services/tester/pytest.ini`. Marca `slow` todo lo que invoque al
modelo, para que `make test-fast` siga siendo rápido. Usa el fixture `session_id` en vez
de un identificador fijo, y `say(...)` en lugar de montar la petición a mano.

Si lo que pruebas es un arreglo de seguridad, ponlo en `test_security.py` citando el
número del hallazgo en `docs/SECURITY.md`, y **añade también** la prueba de que el caso
legítimo sigue funcionando.
