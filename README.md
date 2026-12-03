
Un chatbot que se incrusta en **cualquier página web con una sola etiqueta `<script>`**,
entre un **modelo local en Ollama** y **cualquier proveedor de nube** sin cambiar el orquestador
ni el widget.

Todo corre en Docker Compose sobre OrbStack. Punto de entrada público: **`localhost:8011`**.

```text
navegador → nginx :8011 → FastAPI → LiteLLM → Ollama / proveedores de nube
               ├─ /               demo-site
               └─ /widget/        chat-widget.js
```

---

## Arranque en un comando

```bash
bash scripts/bootstrap.sh
```

Comprueba el entorno, construye el widget, levanta los servicios, aplica los esquemas,
descarga los modelos locales, verifica las claves y prepara el perfil de agencia si está
activo. Termina con una prueba de humo y guarda el reporte en `logs/bootstrap-report.txt`.
Puedes repetirlo conservando el catálogo existente.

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
3. Ejecuta `bash scripts/ci-env.sh` para crear `.env` con secretos si aún no existe.
   Revisa los puertos, modelos y orígenes permitidos.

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

El gateway mantiene los mismos nombres públicos para ambos escenarios.
La configuración de LiteLLM (`services/litellm/config.generated.yaml`) se genera
automáticamente desde [`services/litellm/providers.json`](services/litellm/providers.json)
y `.env` (`make gen-llm`). Cambiar de escenario actualiza `.env` y recrea el gateway:

```bash
make switch-cloud     # LLM_PROFILE=cloud → cadenas de proveedores + fallback local
make switch-local     # LLM_PROFILE=local → solo Ollama local
make llm-cadenas      # muestra la cadena resuelta para cada alias
make llm-check        # sondea cada eslabón y alias sin caché
```

| Nombre público | Escenario `local` | Escenario `cloud` (`LLM_CHAIN_*`) |
|---|---|---|
| `chat-default` | `OLLAMA_CHAT_MODEL` (por defecto 7B) | Cadena `LLM_CHAIN_DEFAULT` (p. ej. `openai,openrouter,local`) |
| `chat-fast` | `OLLAMA_FAST_MODEL` (por defecto 3B) | Cadena `LLM_CHAIN_FAST` |
| `chat-smart` | `OLLAMA_CHAT_MODEL` | Cadena `LLM_CHAIN_SMART` |

En el escenario `cloud`, cada proveedor sin clave en `.env` se omite con aviso y el
modelo local queda siempre como último recurso. `CLOUD_DATA_POLICY=no-entrena`
(valor por defecto en `.env.example`) excluye automáticamente modelos gratuitos que
pueden entrenar con los prompts (`cualquiera` los habilita para demo/pruebas).

Además, **todos los escenarios** registran comodines (`anthropic/*`, `gemini/*`, `openai/*`,
`openrouter/*`, `ollama_chat/*`) para probar un modelo concreto con la master key sin
reiniciar nada, y hay *fallback* automático nube↔nube↔local si algún eslabón falla.


---

## El bloque de la agencia

Tres dominios en contenedores separados, que el chatbot consulta como herramientas.
Se levantan cuando `agencia` está incluido en `COMPOSE_PROFILES`. El bootstrap lo detecta.

```bash
make agencia-up        # inventario + citas + políticas (y su base)
make agencia-seed      # esquema y datos de prueba
make ingest-politicas  # indexa el corpus activo en el RAG
make giro ARGS=clinica # cambia entre modelos declarativos: agencia | clinica | restaurante | saas
make agencia-down      # párralos y observa cómo degrada el chat
```

| Dominio | Qué resuelve | Cómo |
|---|---|---|
| `catalogo` | Ítems, planes, platillos o unidades físicas, atributos, variantes y CTA | SQL sobre `catalogo_item` + `existencias` opcionales |
| `appointments` | Agendar, cancelar y reagendar (duración por servicio y doble turno opcional) | Solapes `[inicio, fin)` por capacidad en Postgres |
| `policies` | Garantías, preparación médica, alergias, SLA o facturación | RAG con pgvector y cuarentena anti-inyección |
| `leads` | Captura de prospectos (`registrar_contacto`) para giros sin agenda o venta consultiva | Tabla `chat_leads` en Postgres con idempotencia y retención |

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
make test                   # batería completa contra el stack
make test-unit              # guardas con gateway adversario (sin escribir en la agenda)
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
services/litellm/             providers.json · config.generated.yaml (generada)
services/admin/               panel de administración (perfil "agencia")
services/tester/              banco de pruebas (perfil "test", bajo demanda)
services/postgres/initdb/     creación de bases y roles
services/postgres/schema.sql  esquema del chat (initdb + make migrate)
scripts/                      bootstrap, smoke, parity, console, switch…
```

## Estabilización de octubre de 2026

El bootstrap aplica los esquemas y conserva un catálogo existente; para cargar
solo datos iniciales usa `bash scripts/agencia-seed.sh --inicializar`.
`make agencia-seed` sigue siendo una recarga explícita con copia previa.

`make smoke` comprueba el perfil actual sin cambiar de proveedor. La comprobación
con cambio de perfil es opcional: `SMOKE_SWITCH_PROFILE=true make smoke`.

`/healthz` del edge exige PostgreSQL y autenticación válida en el gateway. En perfil
local también comprueba que Ollama responda y tenga instalado el modelo principal;
no genera respuestas de prueba en cada sonda.

La retención se ejecuta con `make retencion ARGS=--simular` para revisar y
`make retencion` para aplicar. Incluye mensajes, fichas de conversaciones sin
mensajes restantes, errores, herramientas, citas antiguas, auditoría, intentos de
entrada y sesiones vencidas. Los plazos están en `.env.example`; cero desactiva
la purga de ese dominio. Se hace respaldo antes de borrar. El mantenimiento
se programa externamente; los respaldos cifrados tienen su propia conservación.

Al reindexar políticas se retiran también los fragmentos de un corpus vacío.
Los fragmentos retirados se copian a `ingesta_respaldos` en la misma transacción.

La arquitectura permite cambiar de modelo de negocio sin tocar código mediante paquetes
declarativos en `docs/giros/*/manifest.json` (`agencia`, `clinica`, `restaurante`, `saas`),
incluyendo moneda configurable (`CURRENCY_CODE`), CTAs (`cita`, `url`, `lead`, `ninguno`),
captura de prospectos (`chat_leads`), panel de administración dual (con o sin stock físico),
doble turno horario y duración variable por servicio en la agenda.
