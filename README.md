
Un chatbot que se incrusta en **cualquier página web con una sola etiqueta `<script>`**,
entre un **modelo local en Ollama** y **cualquier proveedor de nube** sin tocar el workflow
ni el widget.

Todo corre en Docker Compose sobre OrbStack. Punto de entrada público: **`localhost:8011`**.

```
              │                                  └──▶ Anthropic · Gemini · OpenAI · OpenRouter
              ├─▶ demo-site (página de prueba)
              └─▶ /widget/chat-widget.js
```

---

## Arranque en un comando

```bash
bash scripts/bootstrap.sh
```

Hace todo: comprueba el entorno, levanta los servicios, espera a que estén sanos, descarga
en `logs/bootstrap-report.txt`. Es idempotente: puedes repetirlo las veces que haga falta.

Cuando termine:

| | |
|---|---|
| Demo con el widget | http://localhost:8011/ |
| API de chat | `POST http://localhost:8011/api/chat` |
| Gateway de modelos | http://127.0.0.1:4000/v1 *(solo desde este Mac)* |

### Antes del primer arranque

1. **OrbStack** abierto.
2. **Ollama nativo** (usa la GPU del Mac; dentro de Docker sólo habría CPU):
   ```bash
   brew install ollama
   launchctl setenv OLLAMA_HOST "0.0.0.0:11434"   # para que los contenedores lo alcancen
   brew services start ollama
   ```
3. El `.env` ya existe con secretos generados. Revísalo si quieres cambiar el puerto,
   el modelo o los orígenes permitidos.

---

## Comandos

```bash
make                  # lista todos los objetivos
make preflight        # comprueba el entorno sin tocar nada
make up / make down   # levanta / detiene el stack
make logs             # sigue los logs
make smoke            # prueba de humo end-to-end
make switch-cloud     # pasa al escenario de nube
make switch-local     # vuelve al modelo local
make pull-models      # descarga los modelos de Ollama
```

---

## Los dos escenarios de inteligencia

proveedor. Cambiar de escenario es una línea en `.env` y recrear un contenedor:

```bash
make switch-cloud     # LLM_PROFILE=cloud → config.cloud.yaml
make switch-local     # LLM_PROFILE=local → config.local.yaml
```

| Nombre público | Escenario `local` | Escenario `cloud` |
|---|---|---|
| `chat-default` | `qwen2.5:7b-instruct` | `CLOUD_CHAT_MODEL` del `.env` |
| `chat-fast` | `qwen2.5:3b-instruct` | `CLOUD_FAST_MODEL` |
| `chat-smart` | `qwen2.5:7b-instruct` | `CLOUD_SMART_MODEL` |

Además, **ambos perfiles** registran comodines (`anthropic/*`, `gemini/*`, `openai/*`,
`openrouter/*`, `ollama_chat/*`), así que puedes pedir un modelo concreto por petición sin
reiniciar nada, y hay *fallback* automático nube↔local si el proveedor activo falla.


---

## El bloque de la agencia

Tres dominios en contenedores separados, que el chatbot consulta como herramientas.
No se levantan con `make up`: viven en el perfil `agencia`.

```bash
make agencia-up        # inventario + citas + políticas (y su base)
make agencia-seed      # esquema y datos de prueba
make ingest-politicas  # indexa docs/politicas/ en el RAG
make agencia-down      # párralos y observa cómo degrada el chat
```

| Dominio | Qué resuelve | Cómo |
|---|---|---|
| `inventory` | Qué unidades hay, de qué color y a qué precio | SQL. **No** usa RAG: 18 combinaciones no son un corpus |
| `appointments` | Agendar, cancelar y reagendar | Huecos calculados; el doble-booking lo impide Postgres |
| `policies` | Garantía, financiamiento, entregas | RAG con pgvector. El único sitio donde aplica |

Apagar un dominio no rompe el chat: responde que ahora no puede consultarlo. Esa
degradación es el criterio de aceptación de la Fase 13, no un efecto secundario.

## El panel de la agencia

Para ajustar horarios, stock, nombres y políticas sin tocar código:

```bash
make panel     # http://localhost:9010 · usuario y contraseña en .env
```

Todo lo que cambies ahí lo usa el chatbot en la siguiente pregunta. No se publica
detrás del edge: escucha solo en loopback y pide contraseña.

## Ver qué está pasando

```bash
make test                   # batería completa en contenedor (45 pruebas)
make test-security          # solo las regresiones de seguridad
make chats                  # últimas conversaciones
make chat SID=<session_id>  # una conversación con sus latencias
make errors                 # errores, con su stage y request_id
make trace RID=<request_id> # un turno completo desde el log de nginx
make logs-ui                # Dozzle: logs en el navegador (127.0.0.1:9999)
```

## Embeber el widget en otra web

1. Añade el origen del sitio a `ALLOWED_ORIGINS` en `.env`.
2. `bash scripts/gen-origins.sh && make up` (recrea nginx).
3. Pega esto antes de `</body>`:

```html
<script
  src="http://localhost:8011/widget/chat-widget.js"
  data-api="http://localhost:8011/api"
  data-title="Asistente"
  data-subtitle="Responde en segundos"
  data-color="#2563eb"
  data-position="bottom-right"
  data-greeting="Hola 👋 ¿En qué te ayudo?"
  defer></script>
```

El widget vive dentro de un Shadow DOM: el CSS del sitio no lo afecta y él no afecta al sitio.
API en `window.ChatWidget`: `.open()`, `.close()`, `.toggle()`, `.reset()`, `.send(texto)`.

---

## Documentación

| Documento | Contenido |
|---|---|
| [`docs/PLAN.md`](docs/PLAN.md) | El plan completo por fases y las decisiones de diseño |
| [`docs/API.md`](docs/API.md) | Contrato de `/api/chat`, errores y límites |
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | Operación diaria y diagnóstico de fallos |
| [`docs/STREAMING.md`](docs/STREAMING.md) | Cómo activar las respuestas token a token |
| [`docs/DEPLOY.md`](docs/DEPLOY.md) | **Cómo replicarlo en otro entorno**, paso a paso |
| [`docs/PENDIENTE.md`](docs/PENDIENTE.md) | Qué queda por hacer y qué mejoraría, priorizado |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Auditoría, arreglos aplicados y riesgos aceptados |
| [`docs/TESTS.md`](docs/TESTS.md) | Las 45 pruebas: qué cubren y qué no |

## Estructura

```
docker-compose.yml            stack principal
docker-compose.ollama.yml     overlay opcional: Ollama en contenedor
services/nginx/               edge: rutas, CORS, rate-limit, SSE
services/demo-site/           página de prueba
services/widget/              widget embebible (src → dist)
services/litellm/             config.local.yaml · config.cloud.yaml
services/admin/               panel de administración (perfil "agencia")
services/tester/              banco de pruebas (perfil "test", bajo demanda)
services/postgres/initdb/     creación de bases y roles
services/postgres/schema.sql  esquema del chat (initdb + make migrate)
scripts/                      bootstrap, smoke, parity, console, switch…
```
