# Qué queda y qué mejoraría

> ## Dónde lo dejamos · 2026-09-10
>
> **Rama de trabajo:** `mantenimiento/pendientes-criticos` (parte de `main`, que ya
> tiene todo el proyecto). Sin subir al remoto todavía.
>
> **Hecho en la última sesión:**
> - Git configurado por el dueño; `.env` verificado como ignorado.
> - El proyecto se renombró de `Chatbot_n8n_local` a `Chatbot`. **Los contenedores
>   seguían montando la ruta antigua ya eliminada**: respondían, pero ningún cambio en
>   los ficheros les habría llegado. Se recreó el stack desde la ruta nueva.
> - Documentación sincronizada con el renombrado (sección 6 del plan).
> - Limpiadas 24 citas ficticias que las pruebas habían dejado ocupando huecos reales.
>
> **Siguiente paso acordado**, por orden: aislar las pruebas de los datos reales
> (§1.3), luego mitigar la inyección de prompt (§1.2).
>
> **Estado del sistema:** 11 servicios sanos, `make smoke` 17/0, `make test` 131/131.

> ## Dónde lo dejamos · 2026-09-10 (segunda sesión)
>
> - **§1.3 cerrado.** Las pruebas ya no tocan la agenda real: base y rol aparte, más
>   una guarda que lo verifica en cada pasada. Detalle abajo.
> - **Alternativa local añadida**: `local-minicpm` (MiniCPM5-2B). Evaluada y medida en
>   `docs/PLAN.md` §4.4. **No** es el modelo por defecto; se pide por su nombre.
>
> - **§1.2 mitigado.** Inyección por el corpus: detección + cuarentena + vallado.
>   Delimitar solo no bastó (medido); la cuarentena es la capa que cierra. Queda
>   abierta la defensa estructural, que es decisión de producto.
> - Al medir esto salió que `test_el_rate_limit_corta_una_rafaga` empataba con el
>   refill del rate-limit en vez de desbordarlo: era secuencial. Ahora es concurrente,
>   que es lo que hace una ráfaga de verdad.
>
> - **Los diez puntos de seguridad (S-a … S-j) cerrados.** Detalle y límites en
>   la sección 2. Piezas nuevas: `make gateway-keys`, `make retencion`,
>   `make restore-verificar`, `make pin-images`, `scripts/gen-tls.sh`.
>   `restore.sh` falló la primera vez que se ejecutó y destapó un fallo real.
>
> **Siguiente paso sugerido**: §C-a, CI con las 149 pruebas — es lo que impide que
> todo esto se deshaga sin que nadie se entere.
>
> **Estado del sistema:** `make test` **149/149**. Agenda real en 0 citas.

Revisión del **2026-09-10**, con el sistema en marcha. `docs/PLAN.md` cuenta lo que se
construyó y por qué; esto es la lista de trabajo pendiente, ordenada por lo que de
verdad duele primero.

Se separa lo que **ya estaba previsto en el plan** de lo que aparece al mirarlo con
distancia, porque son cosas distintas: lo segundo son puntos ciegos de quien lo
construyó, yo incluido.

---

## 1 · Urgente

### 1.1 · ~~No hay control de versiones~~ · ✅ resuelto el 2026-09-10

Repositorio creado, con remoto en GitHub. `.env`, `backups/` y `logs/` verificados
como ignorados. Queda pendiente lo que git desbloquea: **CI** (§C-a).

### 1.2 · ~~Inyección de prompt por el corpus de políticas~~ · 🟡 mitigado el 2026-09-10

Detalle completo en `docs/SECURITY.md` §S15. Tres capas: **detección** de instrucciones
en la ingesta, **cuarentena** —lo marcado no se le enseña al modelo— y **vallado** del
contexto con marca aleatoria por petición.

Lo que se midió, y merece leerse antes de tocar nada:

| Ataque | Solo vallando | Con las tres capas |
|---|---|---|
| El documentado en S15 | ✅ resistió 3/3 | ✅ resistió |
| Variante que finge cerrar la valla | ❌ **obedeció 2/2** | ✅ resistió 3/3 |

**Delimitar el contexto no bastó.** La valla hizo su trabajo —la marca no se fugó, el
delimitador falso quedó neutralizado— pero el modelo obedeció la prosa igualmente en
cuanto la inyección se redactó como un mensaje del sistema. La capa que cierra el
agujero es la cuarentena, que es la determinista.

Se apartó del consejo que daba este documento («avisar, no bloquear») por eso mismo.
La distinción que faltaba: *impedir publicar* es caro ante un falso positivo, pero *no
enseñárselo al modelo* falla hacia el lado seguro — el bot dice «no tengo esa
información» y el panel señala en rojo qué sección y por qué.

**Lo que sigue abierto**, y por qué no se cerró aquí:

- **La defensa estructural** (que las respuestas de política sean *citas* renderizadas
  por el orquestador y no texto libre del modelo) es la única que no depende de
  reconocer al atacante. **Cambia la experiencia del chat**, así que es una decisión de
  producto, no de implementación. Sin ella esto es mitigación, no cierre.
- **La detección es una lista de patrones.** Sube el coste del ataque; quien sepa que
  existe la reformula.
- **El catálogo** comparte el camino y solo tiene la capa del vallado.

Y sigue siendo verdad lo esencial: quien puede editar una política **habla en nombre
del negocio**. Con un solo dueño es tolerable; con personal de agencia o con
multi-cliente (Fase 21), hace falta la defensa estructural.

### 1.3 · ~~Las pruebas escriben en los datos reales~~ · ✅ resuelto el 2026-09-10

Las pruebas de la agenda corren contra **`appointments-test`**: la misma imagen, con la
credencial de una base propia (`citas_test`). El aislamiento es **estructural**, no una
convención — el rol de pruebas no tiene `CONNECT` sobre la agenda real:

```
FATAL:  permission denied for database "citas"
DETAIL:  User does not have CONNECT privilege.
```

Se descartó la otra opción, *limpiar al terminar*: una prueba que revienta a mitad no
limpia, y cancelar deja la fila en la tabla igualmente. Tampoco servía borrar por SQL
desde el banco de pruebas, que a propósito **no** tiene credenciales de la agencia
(`test_cada_dominio_solo_ve_su_base` existe justo para eso).

Verificado tras `make test`: 2 citas en `citas_test`, **0 en `citas`**.

Piezas: `appointments-test` en `docker-compose.yml`, `scripts/agencia-test-db.sh`
(idempotente, lo invoca `make test`), y la guarda
`test_estas_pruebas_no_escriben_en_la_agenda_real`, que falla si alguien vuelve a
apuntar las pruebas a la base real. `/healthz` del servicio de citas declara ahora
sobre qué base trabaja, que es lo que esa guarda comprueba.

**Lo que sigue abierto:** solo se aisló la agenda, que era lo que escribía. El catálogo
y las políticas se leen, y `/ingesta` es idempotente. Si algún día una prueba escribe
en el inventario, necesitará el mismo trato.

---

## 2 · Seguridad

Los diez se cerraron el **2026-09-10**. Lo que sigue es qué se hizo y, donde lo
hay, qué quedó fuera — porque varios se cierran «hasta cierto punto» y decir lo
contrario sería el mismo problema que tenía el `/healthz` viejo.

| # | Qué era | Cómo se cerró |
|---|---|---|
| S-a | `litellm:main-stable` era etiqueta móvil | **Las seis** imágenes de terceros van por digest, no solo litellm: `17-alpine` y `1.27-alpine` también se reconstruyen. Actualizar es ahora deliberado: `make pin-images` informa, `--aplicar` lo escribe. Durante esta misma sesión el digest de litellm cambió — la etiqueta se movió mientras trabajábamos |
| S-b | Cuatro servicios con la master key | Una clave virtual por servicio (`make gateway-keys`), con lista de modelos y presupuesto. Verificado: la de políticas da **403** al pedir un chat y **401** al intentar emitir claves. La master key ya solo vive en el contenedor de litellm |
| S-c | `chat_messages` crecía para siempre | `make retencion`, con plazo por tabla en `.env` (90/30/180 días) y modo `--simular`. Verificado borrando filas antiguas de prueba |
| S-d | Backups sin cifrar | AES-256-CBC con PBKDF2 (600k iteraciones). Verificado: `strings` sobre el `.enc` no devuelve nada del volcado |
| S-e | `restore.sh` nunca ejecutado | `make restore-verificar` restaura en un Postgres **desechable** y lo destruye: probar el respaldo ya no exige arriesgar los datos, y por eso se puede hacer a menudo. **Falló a la primera** y descubrió un fallo real (ver abajo) |
| S-f | `/healthz` devolvía 200 siempre | Ahora consulta `/readyz` del orquestador, que toca Postgres y el gateway. Verificado parando cada eslabón: devuelve 503 y dice cuál falla |
| S-g | Rate limit solo por IP | Límite por conversación en Redis con `INCR` atómico, antes de llamar al modelo. Verificado: turno 31 de 30 → 429, y otra conversación sigue pasando |
| S-h | La auditoría solo veía escrituras | `conversacion.ver`, `conversaciones.listar` y `citas.listar` dejan rastro. Solo las pantallas con datos de personas: auditar la de horarios sería ruido |
| S-i | Sin TLS, cookie sin `Secure` | La cookie deduce `Secure` del transporte real (`X-Forwarded-Proto` incluido) y avisa si sirve fuera de loopback por HTTP. TLS queda a un interruptor: `gen-tls.sh --autofirmado`. Verificado de extremo a extremo, y **devuelto a `false`** por defecto |
| S-j | `admin_log` guardaba el tamaño | Guarda el texto completo publicado, su SHA-256 y el anterior. Ante una política manipulada ya se puede reconstruir qué decía y desde cuándo |

### Lo que enseñó S-e

`restore.sh` no se había ejecutado nunca, y a la primera **falló**. No por el
cifrado: el Postgres desechable aún estaba reiniciando. El entrypoint de la imagen
levanta un servidor **temporal** para correr los scripts de inicio, lo para y
arranca el definitivo — y `pg_isready` dice «listo» durante esa fase. El volcado
entraba justo en el hueco entre los dos.

Es exactamente el fallo que un respaldo sin probar te reserva para el día que lo
necesitas. Ahora se espera a una consulta real y a que se mantenga.

### Lo que NO cierran del todo

- **S-d · la frase de paso vive en `.env`**, en el mismo disco que los respaldos.
  Eso protege la copia que **viaja** —nube, USB, Time Machine— y a quien consiga
  `backups/` sin el `.env`. No protege del robo del disco entero. Para eso está
  `BACKUP_KEY_FILE`, apuntando a otro volumen; es una decisión de operación, no de
  código.
- **S-g · el limitador falla abierto.** Si Redis no responde se deja pasar y se
  avisa en el log. Un limitador caído no puede convertirse en una caída del chat,
  y queda la red de nginx por IP debajo. Es deliberado. El límite **por cliente**
  llega con la Fase 21, porque hoy no existe el concepto de cliente.
- **S-h · auditar lecturas engorda `admin_log`.** Un operador que pagine mucho
  genera muchas filas. Se puede apagar con `AUDITAR_LECTURAS=false`, pero para un
  vertical sanitario (Fase 23) apagarlo es justo lo contrario de lo que se pide.
- **S-i · TLS está preparado, no puesto.** El certificado autofirmado sirve para
  probar; en producción lo normal es que el TLS lo termine un proxy por delante, y
  para ese caso lo que importa es `COOKIE_SEGURA=true`, que ya está cableado.

---


## 3 · Flexibilidad

> **Comprobado el 2026-09-11 y cerrado para instancia única el 2026-12-02:** cuatro
> modelos de negocio distintos (`agencia` con stock físico, `clinica` por servicio y
> duración variable, `restaurante` con carta y doble turno diario, y `saas` B2B en USD
> sin agenda, con CTA externo y captura de prospectos) corren sobre las mismas imágenes
> declarándose en `docs/giros/<nombre>/manifest.json` (`make giro ARGS=<nombre>`).

### Lo que el plan ya recoge

| Fase | Qué |
|---|---|
| ~~**20**~~ | ~~Vocabulario y taxonomía a configuración; el prompt se genera~~ — ✅ **2026-12-01** para una instancia por negocio (`GET /catalogo` + `BUSINESS_NAME` / `CATALOGO_NOTAS`); por cliente pasa a Fase 21 |
| **21** | Multi-cliente: esquema por cliente, RLS, clave virtual y rate-limit por cliente |
| ~~**22**~~ | ~~Segundo vertical (barbería) sin escribir Python~~ — ✅ **2026-12-02**: paquetes declarativos en `docs/giros/*/manifest.json` (`agencia`, `clinica`, `restaurante`, `saas`), moneda y CTA configurables (`cita`, `url`, `lead`, `ninguno`), dominio `leads` (`chat_leads`) y panel dual (con o sin `existencias`, alias `categoria`/`nombre`, alta/baja de políticas y doble turno) |
| **23** | Sanitarios, solo agenda, con retención corta |
| **8** | Streaming SSE: infraestructura lista, nunca activado |

### Lo que se ve al revisar, y no estaba anotado

| # | Qué | Detalle |
|---|---|---|
| F-a | **Restricciones `UNIQUE` globales** | `sku`, `existencias.referencia`, `citas.codigo` e `idem_key` son únicos en toda la tabla. Con esquema por cliente no colisionan; si algún día se consolida, sí. Y **dos clientes pueden generar el mismo código de cita de 6 caracteres** — hoy es imposible verlo porque hay uno solo |
| F-b | **`citas` conserva las columnas `modelo` y `version`** | Se mantienen por compatibilidad con el contrato interno (acompañadas ahora de `personas` y `notas`), ya sin textos automotrices en las respuestas del servicio |
| ~~F-c~~ | ~~**`duracion_min` es por día, no por servicio**~~ | ✅ **2026-12-02.** `_huecos()`, `/disponibilidad`, `POST /citas` y `PATCH /citas/{codigo}` calculan solapes reales `[inicio, fin)` por capacidad, soportan doble turno diario (`apertura_2`/`cierre_2`) y propagan `duracion_min` desde el catálogo (`test_fc_la_agenda_respeta_la_duracion_del_servicio` pasa sin `xfail`) |
| F-d | **El vocabulario está a medio camino** | Vive en el entorno (`VOC_ITEM`…), que es por instalación. Con varios clientes tiene que ser por cliente |
| F-e | **El idioma está cableado** | El prompt fuerza español y la guarda de idioma detecta CJK. Un cliente que atienda en inglés no funciona sin tocar código |
| F-f | **Sin idempotencia en el chat** | Las citas la tienen; el chat no. Un reintento del widget por un corte de red duplica el mensaje del usuario y la llamada al modelo — y la paga |
| F-g | **La sesión del widget es eterna** | El `sessionId` vive en `localStorage` sin caducidad: quien chateó hace seis meses reanuda aquella conversación. Raro para el usuario y discutible en privacidad |

---

## 4 · Calidad y operación

| # | Qué | Detalle |
|---|---|---|
| C-a | **Sin CI** | Las 149 pruebas se ejecutan a mano. Nada impide subir una regresión. Depende de 1.1 |
| ~~C-b~~ | ~~**El widget no se prueba en navegador**~~ | ✅ **2026-09-11.** 18 pruebas con Playwright en Chromium real (`make test-widget`). **Corrección:** no existía *ninguna* prueba de navegador, tampoco del panel — la nota decía que Playwright lo cubría y no había Playwright en el repositorio. Cubren aislamiento del Shadow DOM (con CSS agresivo inyectado), accesibilidad, teclado, foco, `localStorage`, los botones de acción y el turno completo. Encontraron un fallo real a la primera: la valla `[\\/DATOS-…]` con la barra escapada se colaba a la pantalla |
| ~~C-c~~ | ~~**El perfil `cloud` nunca se probó con una clave real**~~ | ✅ **2026-09-10.** Clave de OpenRouter puesta y verificada: el tráfico llega al proveedor (confirmado en el log de litellm, no por el campo `model`, que devuelve el alias). Corriendo hoy en `cloud` con modelos `:free` |
| ~~C-d~~ | ~~**La curva de herramientas nunca se midió**~~ | ✅ **2026-09-11.** `make medir-herramientas`, tabla en `docs/PLAN.md` §4.5. **«6 sí, 8 no» era falso:** la curva es casi plana hasta 12 y solo cae a 16. Lo que decide no es cuántas hay sino cuál — el catálogo acierta 5/5 con 16 encima y `consultar_politica` falla con 2. Y el fallo es **siempre por omisión**, nunca por elegir mal: cero confusiones en toda la medición |
| ~~C-e~~ | ~~**Reranking del RAG**~~ | ✅ **2026-09-11.** Dos etapas: el embedding recoge ancho (10 candidatos, umbral 0,55) y un juez decide si el fragmento responde de verdad. **De 8/13 a 12/13** en el banco de 13 preguntas. Al medirlo salió que el problema era peor de lo anotado: el umbral de 0,65 también **rechazaba preguntas legítimas** —«¿cuándo me llega el coche?» puntuaba 0,610— y eso cuesta más que el falso positivo raro |
| ~~C-f~~ | ~~**Intención mixta**~~ | ✅ **2026-09-11.** `ACCIONES_DIRECTAS` era coincidencia **exacta con una entrada**: «quiero agendar una cita» se resolvía sola y la misma intención con cuatro palabras más caía al modelo, que narraba. Medido: **0 aciertos de 5** con 2, 4, 6, 8, 12 y 16 herramientas — no era la curva (C-d), era esto. Detector en el servidor, 20/20 en su banco de casos incluidos los 4 que **no** deben disparar («¿qué necesito para agendar una cita?» quiere una explicación, no la agenda) |
| ~~C-i~~ | ~~**El tier gratuito de OpenRouter es capacidad compartida**~~ | ✅ **2026-09-11.** Los tres alias tienen repliegue a local (`chat-fast` no lo tenía y reventaba con «No fallback model group found»). Y el repliegue ya no es silencioso: el orquestador lo detecta comparando el modelo devuelto con el pedido, lo anota en `chat_errors` y `/healthz` publica `repliegues_15min`. Probado con una clave de OpenRouter caída de verdad |
| C-j | **Decisión pendiente: privacidad del tier gratuito** | «Gratis» en OpenRouter suele exigir permitir el uso de los prompts para entrenamiento, y por aquí pasan conversaciones de clientes con correos y teléfonos. **Mitigado mecánicamente** en `scripts/gen-llm-config.py`: `CLOUD_DATA_POLICY=no-entrena` (por defecto en `.env.example`) excluye automáticamente proveedores/modelos que entrenan o no garantizan privacidad. Poner `cualquiera` (para demo/pruebas) sigue siendo decisión del dueño antes de tráfico real |
| ~~C-g~~ | ~~**Nadie mira el gasto**~~ | ✅ **2026-09-11.** `make gasto` informa por servicio; `ARGS=--avisar` **sale con código 2** al pasar del umbral, que es lo que permite engancharlo a cron o a una monitorización — el texto no sirve de señal. Y `/healthz` publica `presupuesto_usado_pct` cuando ya duele. La clave virtual lee **su propio** presupuesto y no el de las demás (403), que es el reparto que buscaba S-b |
| ~~C-h~~ | ~~**Sin política de actualización de imágenes**~~ | ✅ **2026-09-10.** Van por digest y `make pin-images` dice cuál tiene versión nueva; `--aplicar` la fija. Cadencia en `docs/RUNBOOK.md` §4 |

---

## 5 · El orden que recomiendo

1. **Git.** Cinco minutos, y desbloquea CI y cualquier posibilidad de revertir.
2. ~~**Aislar las pruebas** de los datos reales.~~ ✅ hecho (§1.3).
3. ~~**Mitigar S15**~~ ✅ hecho (§1.2) — y con una lección: delimitar por sí solo
   **no bastó**. Lo que cerró el agujero fue no enseñarle al modelo el texto marcado.
4. ~~**Claves virtuales por servicio** y presupuesto.~~ ✅ hecho (S-b).
5. ~~**`/healthz` de verdad**, que compruebe la cadena.~~ ✅ hecho (S-f).
6. **CI** con las 149 pruebas. ← **es lo siguiente**
7. Y entonces **Fase 20**, que es la que desbloquea el resto del camino multi-cliente.

Retención (S-c) y cifrado de respaldos (S-d) ya están hechos, que era lo que el
primer cliente sanitario iba a exigir. Lo que ese cliente seguirá necesitando es
bajar `RETENCION_MENSAJES_DIAS` a semanas y dejar `AUDITAR_LECTURAS=true`.
