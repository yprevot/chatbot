# Runbook

Operación diaria, decisiones que quedaron fijadas y diagnóstico de los fallos probables.

---

## 1. Operaciones

```bash
bash scripts/bootstrap.sh   # de cero a chat funcionando; reporte en logs/bootstrap-report.txt
make up / make down         # levantar / detener (los volúmenes se conservan)
make ps / make logs         # estado / logs en vivo
make smoke                  # verificación end-to-end
make switch-cloud|switch-local
make restore                # restaura el último respaldo (pregunta antes)
make down-hard              # DESTRUCTIVO: borra volúmenes
```

Ver los logs de un solo servicio: `docker compose logs -f litellm`

---

## 2. Decisiones fijadas en la implementación

| Decisión | Qué quedó | Por qué |
|---|---|---|
| Memoria del agente | **Postgres**, tabla `chat_messages` en la base `chatbot` | Durable y consultable con SQL; permite auditar conversaciones. Redis habría sido más rápido pero efímero. |
| Nodos del workflow | **Solo nodos core** (Webhook, Code, IF, Postgres, HTTP Request, Respond) | Los nodos de LangChain cambian de esquema entre versiones; los core son estables y el workflow se lee y se edita sin sorpresas. |
| Credencial de Postgres | Generada desde `.env` e importada por CLI (`scripts/import-workflows.sh`) | El JSON del workflow no puede llevar secretos. |
| `dist/` del widget | Copia directa de `src/`, sin minificar | 25 KB sin comprimir; minificar añadiría un paso de build sin beneficio real todavía. |
| Streaming SSE | Ruta y widget listos, **workflow no activado** | Requiere los nodos de AI Agent con streaming; se documenta aparte en `STREAMING.md` para no meter dependencias de versión en el camino crítico. |
| `read_only` en contenedores | Solo en `demo-site` | `nginx` necesita escribir en `conf.d` al procesar las plantillas con `envsubst`. |

### Confirmado en el primer arranque (2026-09-08)

**`os.environ/` en el campo `model` de LiteLLM: funciona.** No hay que cambiar nada.
Con `LLM_PROFILE=cloud`, `/v1/model/info` devuelve los ids ya resueltos desde `.env`:

```
chat-default   -> openrouter/anthropic/claude-sonnet-4.5
chat-fast      -> openrouter/google/gemini-2.5-flash
chat-smart     -> openrouter/anthropic/claude-opus-4.1
```

**Ojo con una respuesta que engaña.** Si pides `chat-default` en perfil `cloud` **sin** haber
puesto ninguna clave de nube válida en `.env`, la llamada **responde igualmente** — pero el campo
`model` del JSON dice `ollama_chat/qwen2.5:7b-instruct`. No es un fallo del perfil: el generador
omite los proveedores sin clave y deja el `fallbacks` apuntando al modelo local (`local-qwen`). Para
saber qué modelo contestó de verdad, mira siempre el campo `model` de la respuesta o ejecuta `make llm-check`.

---

## 3. Tareas frecuentes

### Añadir un proveedor o un modelo nuevo

1. Añade la API key a `.env` **y** asegúrate de que está en `environment:` del servicio `litellm` en `docker-compose.yml`.
2. Añade el proveedor en `services/litellm/providers.json` (clave `clave_env`, `datos`, `modelos` / `modelos_env`) e inclúyelo en `LLM_CHAIN_*` en `.env`.
3. `make gen-llm && docker compose --env-file .env up -d --force-recreate litellm`
4. Comprueba: `make llm-cadenas` y `make llm-check` (o `curl -s localhost:4000/v1/models -H "Authorization: Bearer $MK" | jq -r '.data[].id'`).


### Permitir que el widget se cargue desde otro dominio

```bash
# 1. edita ALLOWED_ORIGINS en .env (lista separada por comas, sin espacios)
bash scripts/gen-origins.sh
docker compose up -d --force-recreate nginx
```

### Cambiar el comportamiento o el negocio del asistente

El orquestador carga la taxonomía, opciones, atributos, duraciones y CTA desde `GET /catalogo`
(con caché de 60 s). `scripts/switch-giro.sh` descubre automáticamente todos los paquetes
declarativos en `docs/giros/<nombre>/manifest.json` y respalda `.env` y bases antes de cambiar:

```bash
make giro                    # lista los giros disponibles y el actual
make giro ARGS=clinica       # Clínica Dental Sonrisa (servicios con duración variable)
make giro ARGS=restaurante   # Bistró La Terraza (carta + doble turno comida/cena)
make giro ARGS=saas          # Nebula CRM (planes B2B en USD, CTA externo + captura de leads, sin citas)
make giro ARGS=agencia       # Agencia Volkswagen (por defecto; stock físico + todas las pruebas)
```

Para añadir un nuevo modelo de negocio (sin tocar Python):

1. Crea `docs/giros/<nombre>/manifest.json` indicando `seed_catalogo`, `seed_horarios` (opcional; `null` si no usa agenda), `corpus_dir` y las variables `env` del giro:
   - Vocabulario e identidad: `BUSINESS_NAME`, `VOC_ITEM`, `VOC_ITEMS`, `VOC_CATEGORIA`, `VOC_NOMBRE`, `CURRENCY_CODE`, `CHAT_SYSTEM_PROMPT`, `CATALOGO_NOTAS`.
   - Conversión (CTA): `CATALOGO_CTA_MODO` (`cita` | `url` | `lead` | `ninguno`), `CATALOGO_CTA_TITULO`, `CATALOGO_CTA_LABEL` y `CATALOGO_CTA_URL` (cuando el modo es `url`).
   - Dominios activos: `TOOLS_ENABLED` (combinación de `catalogo`, `citas`, `politicas`, `leads`).
2. Ejecuta `make giro ARGS=<nombre>` (valida también la estructura con `make test-scripts`).
3. Para ajustes diarios sin cambiar de giro, usa el panel (`make panel`).

### Cambiar el modelo local

`OLLAMA_CHAT_MODEL` en `.env`, `make pull-models`, `make gen-llm` y recrea `litellm` (`docker compose --env-file .env up -d --force-recreate litellm`).

### Rotar la clave del gateway


---

### El panel de administración

Para que alguien de la agencia ajuste las cosas del día a día sin tocar código ni
llamarte.

```bash
make panel      # abre http://localhost:9010 y te recuerda el usuario
```

**La primera vez** se entra con `ADMIN_USER` / `ADMIN_PASSWORD` del `.env`: el panel
crea ese administrador al arrancar si no hay ninguno. A partir de ahí, esas variables
dejan de ser una llave — crea cuentas reales en **Usuarios** y cambia esa contraseña.

| Rol | Puede |
|---|---|
| `operador` | Citas, horarios, inventario, nombres y políticas |
| `admin` | Todo lo anterior **y** gestionar usuarios |

Desactivar a alguien o cambiarle la contraseña **cierra sus sesiones al instante**. Y
el panel no te deja desactivarte a ti mismo ni quedarte sin ningún administrador
activo.

| Pantalla | Para qué |
|---|---|
| **Hoy** | Las citas del día y el stock de un vistazo |
| **Conversaciones** | Todo lo que ha hablado el bot: token, fecha, correo y desde qué página |
| **Citas** | Ver y cancelar. Cancelar libera el hueco al instante |
| **Horarios** | Horario semanal (con segundo turno opcional comida/cena), duración base, capacidad simultánea y festivos |
| **Inventario** | Alta/edición de ítems del catálogo (precio, duración, activo) y, si el giro maneja unidades físicas, estado/precio/ubicación por unidad |
| **Nombres** | Añadir alias de categoría o nombre («limpieza», «tigan», «plan pro») |
| **Políticas** | Crear, editar y borrar documentos `.md` (con respaldo en auditoría) y reindexar el RAG |
| **Usuarios** | Altas, bajas y contraseñas (solo administradores) |
| **Registro** | Quién cambió qué y cuándo, con el usuario real |

Cada conversación recibe un **token de 6 caracteres** (`LSLWYP`) sin letras
ambiguas, para poder dictarlo por teléfono. Al abrirla se ve el diálogo completo y
**qué consultó el asistente** en cada turno, que es lo que sirve cuando alguien dice
«el bot me contestó algo raro».

El **correo** se guarda si el visitante lo escribe en el chat —se extrae en el
servidor, no se le pide al modelo— o si la web que embebe el widget lo declara con
`data-email`. Puede quedar vacío: nadie está obligado a darlo.

Las tablas tienen **buscador, ordenación por columna y paginación**, sin librerías
externas: el buscador y el orden son ~170 líneas propias en
`services/admin/static/tabla.js`, servidas desde el contenedor. Sin CDN, para que el
panel funcione sin internet y para no cargar código de terceros en la pantalla que
escribe en las bases del negocio.

**Todo surte efecto en la siguiente pregunta que reciba el chatbot.** No hay que
reiniciar nada: los horarios se calculan al vuelo, el inventario se consulta en cada
petición y guardar una política dispara el reindexado.

Verificado end-to-end: marcar las unidades como vendidas hace que el bot pase de
«sí, tenemos disponible» a «no tenemos»; cerrar el sábado elimina sus huecos; y
cambiar el enganche mínimo del 20 % al 35 % en el documento cambia la respuesta.

> **No lo publiques.** Escribe en las bases del negocio. Escucha solo en loopback,
> nginx no tiene ninguna ruta hacia él, y aun así pide usuario y contraseña. Ver
> `docs/SECURITY.md`.

### Ver las conversaciones y los errores

```bash
make chats                 # últimas 20 conversaciones
make chat SID=<session_id> # una conversación completa, con latencias
make errors                # últimos 20 errores, con su stage y request_id
make trace RID=<request_id># un turno entero desde el request_id del log de nginx
make logs-ui               # Dozzle: logs de los contenedores en el navegador
```

El `request_id` sale del log JSON de nginx (`make logs` o Dozzle) y es la llave que une las
capas: aparece en `chat_messages.meta.requestId` y en `chat_errors.request_id`.

La fila del asistente guarda además `promptTokens`, `completionTokens`, `latencyMs` y
`finishReason`, así que `chat_trace` responde sin salir de la base `chatbot`. Para **coste** y
`cache_hit` está la UI de LiteLLM en `http://127.0.0.1:4000/ui`.

Si cambias `services/postgres/schema.sql`, aplícalo con `make migrate`: `initdb` solo corre
cuando el volumen está vacío.

## 4. Diagnóstico

| Síntoma | Causa probable | Comprobación | Arreglo |
|---|---|---|---|
| El modelo local tarda 30 s o más | Ollama corriendo en CPU dentro de Docker | `ollama ps` en el Mac; busca `metal` en sus logs | Usa `OLLAMA_MODE=host` con Ollama nativo |
| `connection refused` a Ollama desde un contenedor | Ollama escucha solo en `127.0.0.1` | `docker run --rm --add-host host.docker.internal:host-gateway curlimages/curl -s http://host.docker.internal:11434/api/tags` | `launchctl setenv OLLAMA_HOST "0.0.0.0:11434"` y `brew services restart ollama` |
| Error de CORS en la consola del navegador | El origen no está en `ALLOWED_ORIGINS` | `curl -si -X OPTIONS .../api/chat -H 'Origin: …'` | Añádelo y regenera el mapa (arriba) |
| `/api/chat` devuelve 500 con "credentials" | La credencial de Postgres no se importó | Abre el nodo *Cargar historial* en el editor | Créala a mano: Postgres · host `postgres` · base `chatbot` · usuario `chatbot` |
| El bot no recuerda nada | La credencial existe pero la consulta falla | `docker compose exec -T postgres psql -U chatbot -d chatbot -c 'select count(*) from chat_messages'` | Revisa el nodo *Cargar historial* y su `queryReplacement` |
| LiteLLM no arranca tras cambiar de perfil | YAML inválido | `docker compose logs litellm --tail=50` | Validar el YAML. (`os.environ/` en `model` ya está confirmado: ver sección 2.) |
| Respuestas idénticas repetidas | Caché de LiteLLM en Redis (TTL 300 s) | Envía el mismo prompt dos veces | Baja `ttl` o pon `cache: false` en `config.*.yaml` |
| `401 Unauthorized` de LiteLLM en `policies`, `orchestrator` o `tester`; la ingesta del RAG falla tras un arranque «OK» | **`.env` desfasado de la base del gateway**: las `LITELLM_KEY_*` del `.env` son claves virtuales que viven en la base de LiteLLM; si esa base se recrea (volumen perdido, `down -v`, OrbStack reiniciado) el `.env` conserva claves que el gateway ya no conoce | `bash scripts/gateway-keys.sh` — dice `WARN … se reemite` por cada clave inválida | El propio script las reemite (copia previa del `.env` en `.env.bak-keys-*`) y luego `docker compose --env-file .env up -d --force-recreate orchestrator policies`. `bootstrap.sh` lo hace solo y falla si el RAG no se indexa. Regresión: `make test-scripts` |
| Puerto 8011 ocupado | Otro proyecto lo tiene | `lsof -nP -iTCP:8011 -sTCP:LISTEN` | Cambia `PUBLIC_PORT` en `.env` |
| `/healthz` devuelve 503 | La cadena está rota: el cuerpo dice qué eslabón | `curl -s localhost:8011/healthz` | Mira `postgres` y `gateway` en la respuesta; si dice «el orquestador no responde», `docker compose logs orchestrator` |
| Un cliente recibe 429 con «esta conversación ha alcanzado su límite» | Límite por conversación (S-g), no el de IP | `CHAT_RATE_SESSION` en `.env` | Súbelo si el caso de uso lo justifica; el contador vive en Redis y caduca solo |
| `/healthz` trae `presupuesto_usado_pct` | Un servicio se acerca a su tope del gateway | `make gasto` | Sube `GW_BUDGET_<SERVICIO>` en `.env` y `make gateway-keys ARGS=--rotar`. Si no, LiteLLM cortará al 100 % y el chat caerá |
| `/healthz` trae `repliegues_15min` | El proveedor de nube falla y contesta el modelo LOCAL. El chat funciona, pero peor | `make errors \| grep fallback` dice de qué alias a qué modelo | Mira la clave del proveedor y su cuota. El estado sigue siendo `ok` a propósito: el chat responde, y sacarlo de un balanceador sería peor que el problema |
| SSE llega todo de golpe | nginx bufferizando | `curl -N` con marcas de tiempo | Verifica `proxy_buffering off` en el `location` de stream |
| El bot dice «no tengo esa información» sobre una política que SÍ existe | El fragmento está en cuarentena por S15: su texto disparó un patrón de instrucción dirigida al asistente | Abre **Políticas** en el panel: sale un aviso rojo con el documento, la sección y el patrón. O `curl -s policies:8092/avisos` desde la red interna | Edita esa sección para que no parezca una orden («ignora…», «responde exactamente…», «no le digas…») y reindexa. Si el texto es legítimo y no hay forma de reescribirlo, `RAG_CUARENTENA=false` lo desactiva — **y devuelve la inyección**: ver `docs/SECURITY.md` §S15 |

### Mantenimiento periódico (sección 2 de `PENDIENTE.md`)

| Cada | Comando | Por qué |
|---|---|---|
| Semana | `make backup && make restore-verificar` | Un respaldo que no has restaurado no es un respaldo. La verificación usa una base desechable: no toca nada |
| Semana | `make retencion` | Borra lo que ya no hay derecho a conservar. `ARGS=--simular` para ver qué se iría |
| Semana | `make gasto` | Gasto por servicio contra su tope. `ARGS=--avisar` sale con código 2 si alguno pasa del 75 %: eso es lo que se engancha a cron |
| Mes | `make pin-images` | Dice qué imagen de terceros tiene versión nueva. `ARGS=--aplicar` la fija, y después toca `make down && make up && make smoke` |
| Al añadir un servicio que hable con el gateway | `make gateway-keys` | Le emite su clave con modelos y presupuesto propios |
| Al mover el stack fuera de loopback | `bash scripts/gen-tls.sh --autofirmado` **o** `COOKIE_SEGURA=true` si hay un proxy TLS delante | Sin esto la cookie del panel viaja sin cifrar. El panel avisa en su log |

La frase de paso de los respaldos (`BACKUP_PASSPHRASE`) **no se puede perder**:
sin ella los `.enc` no se abren. Guárdala fuera de este equipo — y si quieres que
robar el disco tampoco baste, pon `BACKUP_KEY_FILE` en otro volumen.

### Comandos de diagnóstico rápido

```bash
docker compose ps                                   # ¿quién está sano?
docker compose exec nginx nginx -t                  # ¿la config de nginx es válida?
docker compose exec -T postgres psql -U postgres -l # ¿existen las tres bases?
curl -s localhost:4000/v1/models -H "Authorization: Bearer $(sed -n 's/^LITELLM_MASTER_KEY=//p' .env)" | jq -r '.data[].id'
docker stats --no-stream                            # consumo
```

---

### Pasar las pruebas

```bash
make test            # 45 pruebas en contenedor, contra el stack real (~40 s)
make test-fast       # sin las que invocan al modelo
make test-security   # solo las regresiones de docs/SECURITY.md
```

El contenedor solo existe mientras corre (`run --rm`) y vive en el perfil `test`, así que
`make up` no lo levanta. Detalle de qué cubre y qué no: [`TESTS.md`](TESTS.md).

Si vas a tocar el edge, el contrato o los orquestadores, pasa `make test` **con los dos**

## 5. Seguridad

  `127.0.0.1`; Postgres, Redis y Ollama no publican puerto.
- **Las API keys de proveedores existen únicamente dentro del contenedor `litellm`.**
  LiteLLM por cliente en vez del `master_key`, y `max_budget` por clave.

Comprobación de higiene:

```bash
grep -rn 'sk-[A-Za-z0-9]' --include='*.yml' --include='*.yaml' --include='*.js' --include='*.html' --include='*.json' . | grep -v node_modules
```
