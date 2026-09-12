# Plan de implementación — Chatbot embebible (n8n + LiteLLM + Ollama) sobre OrbStack

> **Documento de trabajo para agentes implementadores.**
> Cada fase está pensada para ser ejecutada por un agente distinto, en orden, sin necesidad
> de leer las fases posteriores. Cada fase declara: objetivo, archivos que crea, contenido
> clave, criterios de aceptación verificables por comando, y qué **no** debe tocar.
>
> Repositorio: `Chatbot` (renombrado desde `Chatbot_n8n_local` el 2026-09-10, tras retirar n8n en la Fase 17)
> Runtime: OrbStack (macOS, Apple Silicon M4 Max 48 GB) + Docker Compose v2
> Puerto público local: **8011**
> Fecha del plan: 2026-09-08

---

## 0. Estado de implementación (actualizado 2026-09-08)

El sistema **está construido y verificado funcionando** en la máquina: `scripts/bootstrap.sh`
levanta el stack de cero y la prueba de humo pasa en verde (17 PASS / 0 FAIL). Esta sección
registra lo que se implementó, en qué se apartó del plan original y qué defectos aparecieron al
ejecutarlo de verdad, según la regla 11.9 ("si algo del plan resulta ser falso, se corrige en
este documento").

| Fase | Estado | Nota |
|---|---|---|
| 0 · Preflight | ✅ `scripts/preflight.sh` | Incluye la comprobación de Ollama desde dentro de un contenedor. La rama `host` estaba muerta por el bug 12 |
| 1 · Esqueleto | ✅ | `.env` generado con secretos reales; `Makefile` con 18 objetivos |
| 2 · Postgres + Redis | ✅ | 3 bases + esquema `chat_messages` y vista `chat_sessions`. El esquema no llegaba a crearse por el bug 11 |
| 3 · n8n | ✅ | `n8nio/n8n:2.37.10`, solo en `127.0.0.1:5678` |
| 4 · LiteLLM | ✅ | `config.local.yaml` y `config.cloud.yaml`, 10 modelos cada uno |
| 5 · nginx + demo | ✅ | CORS con allowlist, rate-limit, errores JSON uniformes |
| 6 · Widget | ✅ | 25 557 bytes, Shadow DOM, accesible, con *fallback* de streaming |
| 7 · Workflow | ✅ | `n8n/workflows/chatbot.json`, 11 nodos. Quedaba despublicado al importar: bug 13 |
| 8 · Streaming | ⚠️ Preparado, no activado | Ver `docs/STREAMING.md` |
| 9 · Endurecimiento | ✅ | Límites, rotación de logs, `no-new-privileges`, backup/restore |
| 10 · Docs + smoke | ✅ | `README.md`, `API.md`, `RUNBOOK.md`, `smoke-test.sh` |
| 11 · Orquestador intercambiable | ✅ | `services/orchestrator` (FastAPI, 41 MB). `make switch-n8n` / `make switch-service`. Paridad verificada con `make parity` |
| 12 · Observabilidad | ✅ | `chat_errors`, vista `chat_trace`, Dozzle en `127.0.0.1:9999`, `make chats/chat/errors/trace` |
| 13 · Bucle de herramientas | ✅ | Bucle acotado, `TOOLS_ENABLED`, tabla `tool_calls`, degradación sin 502 |
| 14 · Inventario | ✅ | 97 unidades físicas, 4 redes de desambiguación semántica |
| 15 · Citas + widget | ✅ | Anti doble-booking verificado con 6 peticiones simultáneas. Campo `ui` en el contrato |
| 16 · Políticas (RAG) | ✅ | pgvector + prefijos de tarea. Umbral con límite documentado |
| 17 · Retirada de n8n | ✅ | Orquestador único. Un puerto y un volumen menos |
| 18 · Panel de administración | ✅ | Siete pantallas en `127.0.0.1:9010`, con auditoría. Sin JS de terceros |
| 19 · Catálogo ⊥ existencias | ✅ | Modelo genérico. 18 items, 97 unidades y 39 alias migrados |
| 19b · Usuarios del panel | ✅ | Cuentas reales, sesiones revocables, roles. Adelantada desde la 21 |
| 19c · Conversaciones en el panel | ✅ | Token, fecha, correo y sitio. Rol de solo lectura sobre la base del chat |
| 20 · Vocabulario en configuración | 📋 Propuesta | El prompt y las herramientas se generan |
| 21 · Multi-cliente | 📋 Propuesta | Un esquema por cliente + RLS + clave virtual por cliente |
| 22 · Segundo vertical (barbería) | 📋 Propuesta | Alta sin escribir Python. Duración por servicio |
| 23 · Sanitarios (solo agenda) | 📋 Propuesta | Sin consulta clínica. El control principal es la retención del transcript |

### Desviaciones respecto al plan y por qué

1. **No hay `services/nginx/nginx.conf`.** Toda la configuración vive en
   `templates/default.conf.template` (`log_format`, `limit_req_zone` y `map` son directivas
   de contexto `http`, y `conf.d/*.conf` se incluye dentro de `http`). Un archivo menos que
   mantener sincronizado.

2. **`envsubst` necesita un filtro.** La imagen oficial de nginx sustituye *todas* las
   variables de entorno en las plantillas, lo que destrozaría `$host`, `$http_origin`,
   `$request_id`… Se resolvió con `NGINX_ENVSUBST_FILTER=^NGX_` y renombrando las variables
   de plantilla al prefijo `NGX_`.

3. **`allowed_origins.map` se genera en el host, no en el contenedor.** El plan proponía un
   script en `/docker-entrypoint.d/`, que depende del bit de ejecución sobreviviendo al bind
   mount desde macOS. `scripts/gen-origins.sh` lo genera antes de levantar y se monta como
   archivo de solo lectura: determinista e inspeccionable.

4. **`proxy_pass` usa variables y el resolver de Docker** (`127.0.0.11`). Con un hostname
   literal, nginx resuelve al cargar la configuración y **no arranca** si n8n aún no existe.

5. **El workflow usa solo nodos core** (Webhook, Code, IF, Postgres, HTTP Request, Respond)
   en lugar de los nodos de LangChain. Los esquemas JSON de los nodos de IA cambian entre
   versiones de n8n y no se pueden dar por buenos sin ejecutarlos; los core son estables.
   Consecuencia: la memoria es SQL explícito sobre `chat_messages` —más transparente y
   auditable— y el streaming queda fuera del camino crítico (desviación 6).

6. **Fase 8 entregada como infraestructura, no como workflow.** nginx y el widget están
   completos; el workflow de streaming requiere los nodos de AI Agent y se documenta paso a
   paso en `docs/STREAMING.md` en lugar de incluir un JSON sin verificar.

7. **La clave del gateway llega a n8n por `$env`**, no por credencial, con
   `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`. Elimina una credencial manual. La credencial de
   Postgres sí se genera desde `.env` e importa por CLI.

8. **`read_only: true` solo en `demo-site`.** `nginx` escribe en `conf.d` al procesar las
   plantillas.

9. **Añadido `scripts/bootstrap.sh`**, no previsto en el plan: ejecuta las fases 0 y 5–10 en
   un solo comando y deja un reporte completo en `logs/bootstrap-report.txt`.

10. **`chmod -R a+rX` es obligatorio antes de levantar.** Los archivos escritos a través del
    puente de archivos llegan con permisos restrictivos y los contenedores que corren como
    usuario sin privilegios (postgres, nginx) no pueden leerlos. `bootstrap.sh` lo hace.

### Verificación en la máquina — hecha el 2026-09-08

`scripts/bootstrap.sh` se ejecutó de cero (con `down -v` previo) y terminó en **BOOTSTRAP OK**:
preflight 12 PASS / 0 FAIL, prueba de humo 17 PASS / 1 WARN / 0 FAIL. Resultado de cada punto
que quedaba abierto:

| Punto pendiente | Resultado |
|---|---|
| `os.environ/` en el campo `model` de LiteLLM | **Funciona.** En perfil `cloud`, `/v1/model/info` devuelve `chat-default -> openrouter/anthropic/claude-sonnet-4.5`. No hay que sustituir nada por ids literales. Ver `docs/RUNBOOK.md` §2. |
| `typeVersion` de los nodos contra n8n 2.37.10 | **Correctos.** Los 11 nodos importan sin avisos. |
| Formato de `n8n import:credentials` | **Correcto.** `Successfully imported 1 credential`. |
| Ollama en `host.docker.internal:11434` | **Alcanzable**, y sin tocar `OLLAMA_HOST` (ver desviación 12). |

La única WARN es el perfil `cloud`: las cuatro claves de proveedor (`ANTHROPIC_API_KEY`,
`GEMINI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`) están vacías en `.env`. El
**mecanismo de cambio sí está verificado** —`switch-profile.sh` recrea litellm con
`config.cloud.yaml` y los alias resuelven a los ids de OpenRouter—; lo que no se puede probar
sin clave es la llamada real al proveedor. Para cerrar el escenario B basta con poner una clave
y repetir la prueba de humo; **no hay que tocar n8n ni el widget**.

⚠️ **Cuidado con un falso positivo.** En perfil `cloud` sin clave, `/v1/chat/completions`
**responde 200** en lugar de fallar: el `fallbacks: chat-default: ["local-qwen"]` de
`config.cloud.yaml` desvía la petición al modelo local. La única señal de qué modelo contestó
es el campo `model` de la respuesta. Es la razón por la que la prueba de humo no puede
distinguir "nube funcionando" de "nube caída al local" por el código HTTP.

### Defectos encontrados al ejecutar y cómo se corrigieron

Los cuatro se descubrieron en la primera ejecución real y están arreglados en el código.

11. **`initdb` no creaba el esquema del chat** — era el fallo que abortaba el bootstrap.
    `services/postgres/initdb/01-databases.sh` abría la última conexión con `--host 127.0.0.1`,
    pero durante `initdb` Postgres arranca con `listen_addresses=''` y solo escucha en el socket
    Unix. La conexión TCP era rechazada, `set -e` abortaba el entrypoint, el contenedor
    reiniciaba con un directorio de datos a medio inicializar (bases sí, `chat_messages` no) y
    los `depends_on: service_healthy` caían con *"container chatbot-postgres is unhealthy"*.
    **Arreglo:** se quitó `--host`; se usa el socket Unix, donde `initdb` deja auth `trust`.

12. **`env_get` no descartaba el comentario en línea.** `OLLAMA_MODE=host   # host | container`
    devolvía `host   # host | container`, así que `[ "$OLLAMA_MODE" = "host" ]` era falso y
    `preflight.sh` se iba por la rama de *container* **sin avisar**: las tres comprobaciones de
    Ollama —incluida la de alcanzabilidad desde un contenedor, que el propio plan señala como
    "el punto que más falla"— nunca llegaron a ejecutarse. Afectaba igual a `pull-models.sh`,
    `switch-profile.sh` y `smoke-test.sh`.
    **Arreglo:** `env_get` en `scripts/lib.sh` recorta el comentario y los espacios finales
    (misma regla que aplica Compose) y respeta los valores entrecomillados.

13. **El workflow se importaba despublicado.** n8n 2.x responde al import con
    *"Deactivating workflow"*, de modo que el webhook de producción **no** quedaba registrado y
    `/api/chat` habría devuelto 404 pese a que el import decía "Successfully imported".
    Además el verbo cambió: `update:workflow --active=true` está obsoleto y n8n redirige a
    `publish:workflow --id=<id>`.
    **Arreglo:** `import-workflows.sh` publica el workflow antes de reiniciar n8n.

14. **`pull-models.sh` redescargaba `nomic-embed-text` en cada pasada.** `ollama list` siempre
    imprime la etiqueta (`nomic-embed-text:latest`), que nunca coincidía con el nombre sin
    etiqueta del `.env`. Rompía la regla 8 (idempotencia).
    **Arreglo:** se normaliza a `:latest` antes de comparar.

### Otros cambios hechos durante la verificación

15. **Postgres 16 → 17.** n8n 2.37.10 avisa en cada llamada al CLI: *"Postgres 16 is outside the
    supported range and receives compatibility support only. Upgrade to Postgres 17 or newer."*
    Se subió a `postgres:17-alpine` mientras el volumen estaba vacío, que es cuando sale gratis;
    más adelante habría exigido *dump* y *restore*. El aviso desaparece y el bootstrap completo
    vuelve a pasar en verde.

16. **`OLLAMA_HOST=0.0.0.0` no es necesario en OrbStack.** El plan (§9) prescribe
    `launchctl setenv OLLAMA_HOST "0.0.0.0:11434"` para que los contenedores alcancen Ollama.
    En OrbStack **no hace falta**: con Ollama escuchando solo en `127.0.0.1:11434`, un
    contenedor llega igualmente por `host.docker.internal`. Se dejó sin tocar a propósito —
    forzar `0.0.0.0` expondría Ollama a toda la red local del portátil sin ninguna ganancia.
    Mantener la receta del §9 solo como plan B para Docker Desktop / Colima.


---

## 1. Objetivo y alcance

Construir un subsistema en Docker Compose que sirva un **chatbot embebible en cualquier página
web** con un solo `<script>`, orquestado por **n8n**, con la inteligencia detrás de un **gateway
LiteLLM** que permite cambiar entre un modelo **local en Ollama** y cualquier **proveedor de nube**
(Anthropic, Google, OpenAI, OpenRouter, …) sin tocar el workflow ni el widget.

Dentro del alcance:

- Stack completo en Docker Compose, arrancable con un comando.
- Un único punto de entrada HTTP en `localhost:8011` (nginx).
- Página de prueba servida en su propio contenedor.
- Widget JS embebible, sin dependencias, aislado por Shadow DOM.
- Persistencia (Postgres) y caché/rate-limit (Redis).
- Dos escenarios de inteligencia intercambiables por variable de entorno.

Fuera del alcance (fases futuras, no en este plan):

- RAG / base vectorial.
- Autenticación de usuarios finales del chat.
- Despliegue en producción fuera del Mac (el plan sí deja el stack portable, pero no incluye CI/CD).

---

## 2. Decisiones ya tomadas (no reabrir sin consultar)

| Decisión | Elección | Razón |
|---|---|---|
| Capa de enrutado LLM | **Gateway LiteLLM** (proxy OpenAI-compatible) | n8n siempre llama a la misma URL y al mismo nombre de modelo; cambiar de proveedor es editar YAML/`.env`, no el workflow. |
| Widget | **JS vanilla propio**, servido por nginx | Control total de diseño, dominio y transporte; sin depender del formato del widget oficial de n8n. |
| Modelo local por defecto | **`qwen2.5:7b-instruct`** en Ollama | ~4.7 GB en Q4, muy bueno en español y en seguimiento de instrucciones, buena relación calidad/velocidad. |
| Orquestador | ~~n8n~~ → **servicio propio** (`services/orchestrator`, FastAPI) | n8n era el requisito inicial, pero es *fair-code* (`LicenseRef-n8n-sustainable-use`), no open source, y desde la Fase 13 no podía ejecutar el bucle de herramientas. **Retirado en la Fase 17.** Se pierde la edición visual; se gana no depender de una licencia restrictiva. |
| Postgres | **Sí, necesario** | Persistencia de n8n (credenciales, ejecuciones), memoria de conversación del agente, y base de LiteLLM (claves virtuales y gasto). |
| Redis | **Sí, recomendado** | Caché de respuestas y router de LiteLLM, rate-limit por sesión, y habilita el *queue mode* de n8n en el futuro. Se activa siempre; si se quiere prescindir de él, hay que desactivar la caché en `config.*.yaml` y comentar el servicio. |

### 2.1 Decisión crítica de plataforma: Ollama **no** usa la GPU dentro de Docker en macOS

En Apple Silicon, los contenedores (Docker Desktop, OrbStack o Colima) **no tienen acceso a la GPU
del Mac**: Apple no expone una API de GPU a su motor de virtualización, así que un Ollama
contenerizado corre solo en CPU y es notablemente más lento. Ollama nativo en macOS sí usa Metal.

Por eso el plan define **dos modos de Ollama**, seleccionables sin tocar el resto del stack:

- **`OLLAMA_MODE=host`** *(por defecto en este Mac)* — Ollama instalado nativamente
  (`brew install ollama`), los contenedores lo alcanzan en `http://host.docker.internal:11434`.
  Usa Metal, es el modo rápido.
- **`OLLAMA_MODE=container`** — Ollama como servicio Docker (perfil `ollama-container`),
  alcanzable en `http://ollama:11434`. Solo CPU en macOS, pero hace el stack 100 % portable a un
  servidor Linux con GPU NVIDIA.

Ambos modos exponen la **misma URL lógica** al gateway: la variable `OLLAMA_BASE_URL`.

---

## 3. Arquitectura

```
                    Navegador (cualquier página web)
                              │
                    <script src=".../widget/chat-widget.js">
                              │  POST /api/chat   (CORS con allowlist)
                              ▼
            ┌──────────────────────────────────────────┐
   :8011 ──▶│  nginx  (edge / único punto público)      │
            │   /            → demo-site                │
            │   /widget/*    → estáticos del widget     │
            │   /api/chat    → n8n webhook              │
            │   /api/chat/stream → n8n webhook (SSE)    │
            │   /healthz     → 200                      │
            └───┬───────────────────────┬───────────────┘
                │                       │
        ┌───────▼────────┐      ┌───────▼──────────────┐
        │  demo-site     │      │  n8n  (orquestador)  │◀── editor en 127.0.0.1:5678
        │  nginx:alpine  │      │  webhook → AI Agent  │
        └────────────────┘      └───┬──────────┬───────┘
                                    │          │ memoria de chat
                       modelo (OpenAI-compat)  │
                                    ▼          ▼
                        ┌────────────────┐  ┌──────────────┐
                        │  LiteLLM :4000 │  │  postgres    │
                        │  chat-default  │  │  n8n/litellm │
                        │  chat-fast     │  └──────────────┘
                        │  chat-smart    │  ┌──────────────┐
                        └──┬──────────┬──┘  │  redis       │
                           │          │     │  caché/rate  │
              ESCENARIO A  │          │  ESCENARIO B       │
                           ▼          ▼     └──────────────┘
                  ┌────────────────┐  ┌────────────────────────────┐
                  │ Ollama         │  │ Anthropic / Google / OpenAI│
                  │ qwen2.5:7b     │  │ OpenRouter / …             │
                  │ host o cont.   │  │ (API keys solo en LiteLLM) │
                  └────────────────┘  └────────────────────────────┘
```

### 3.1 Servicios

| Servicio | Imagen (fijar tag) | Puerto host | Puerto interno | Depende de |
|---|---|---|---|---|
| `nginx` | `nginx:1.27-alpine` | **8011** → 80 | 80 | `demo-site`, `n8n` |
| `demo-site` | `nginx:1.27-alpine` | — | 80 | — |
| `n8n` | `n8nio/n8n:2.37.10` | `127.0.0.1:5678` | 5678 | `postgres`, `litellm` |
| `litellm` | `ghcr.io/berriai/litellm:main-stable` (fijar digest o tag con versión) | `127.0.0.1:4000` | 4000 | `postgres`, `redis` |
| `postgres` | `postgres:17-alpine` | — (opcional `127.0.0.1:5432`) | 5432 | — |
| `redis` | `redis:7-alpine` | — | 6379 | — |
| `ollama` *(perfil `ollama-container`)* | `ollama/ollama:latest` | — | 11434 | — |

Reglas de red y puertos:

- **Solo `nginx` publica en `0.0.0.0`** (puerto 8011). Todo lo demás, o no publica, o publica en
  `127.0.0.1` para administración.
- Red única de Compose: `chatnet` (bridge). Los servicios se resuelven por nombre.
- `postgres`, `redis` y `ollama` **nunca** se exponen fuera de la red interna.
- OrbStack además ofrece dominios `*.orb.local` (ej. `n8n.chatbot.orb.local`); son un extra
  opcional para comodidad, **no** una dependencia del diseño.

### 3.2 Volúmenes

| Volumen | Montado en | Contenido |
|---|---|---|
| `pgdata` | `postgres:/var/lib/postgresql/data` | Bases `n8n`, `litellm`, `chatbot` |
| `redisdata` | `redis:/data` | AOF |
| `n8n_data` | `n8n:/home/node/.n8n` | Config, claves, binarios de nodos |
| `ollama_models` *(solo perfil container)* | `ollama:/root/.ollama` | Modelos descargados |
| bind `./services/widget/dist` | `nginx:/usr/share/nginx/html/widget:ro` | Widget servido |
| bind `./services/nginx/templates` | `nginx:/etc/nginx/templates:ro` | Plantillas de config (`envsubst`) |
| bind `./services/litellm` | `litellm:/app/config:ro` | `config.*.yaml` |
| bind `./services/demo-site/public` | `demo-site:/usr/share/nginx/html:ro` | Página de prueba |
| bind `./n8n/workflows` | `n8n:/workflows:ro` | Workflows importables por CLI |

---

## 4. Los dos escenarios de inteligencia y cómo se cambia entre ellos

Todo el stack habla **un solo dialecto**: el API OpenAI-compatible de LiteLLM en
`http://litellm:4000/v1`, autenticado con `LITELLM_MASTER_KEY`. n8n nunca conoce el proveedor real.

### 4.1 Nombres públicos de modelo (contrato estable)

n8n y cualquier otro cliente **solo** usan estos tres nombres. Nunca un id de proveedor.

| Nombre público | Uso | Escenario A (local) | Escenario B (nube) |
|---|---|---|---|
| `chat-default` | El chat del widget | `qwen2.5:7b-instruct` | el modelo de nube elegido |
| `chat-fast` | Clasificación, títulos, respuestas cortas | `gemma3:4b` | el modelo barato/rápido del proveedor |
| `chat-smart` | Escalado para consultas difíciles | `qwen2.5:7b-instruct` | el modelo tope del proveedor |

Añadir un cuarto nombre (`chat-embed`, `chat-vision`, …) es solo añadir una entrada al YAML.

### 4.2 Mecanismo de cambio

`LLM_PROFILE` en `.env` selecciona el archivo de configuración que carga LiteLLM:

```
LLM_PROFILE=local   →  /app/config/config.local.yaml
LLM_PROFILE=cloud   →  /app/config/config.cloud.yaml
```

En Compose: `command: ["--config", "/app/config/config.${LLM_PROFILE}.yaml", "--port", "4000"]`.

Cambiar de escenario:

```bash
sed -i '' 's/^LLM_PROFILE=.*/LLM_PROFILE=cloud/' .env
docker compose up -d --force-recreate litellm
```

**Ambos archivos declaran el catálogo completo de modelos** (locales *y* de nube, incluidos
comodines `anthropic/*`, `gemini/*`, `openai/*`, `openrouter/*`). Lo único que cambia entre ellos
es a qué apunta `chat-default` / `chat-fast` / `chat-smart` y el orden de *fallbacks*. Consecuencia:

- Cambio **global** de escenario → una línea en `.env`.
- Cambio **puntual** por petición → n8n puede pedir `anthropic/claude-…` o `local-qwen` por nombre,
  en cualquier perfil, sin reiniciar nada.
- **Fallback automático** entre escenarios → `litellm_settings.fallbacks` (ej. si la nube falla,
  responde el modelo local, y viceversa).

### 4.3 Dónde viven las claves

Las API keys de proveedores existen **solo** dentro del contenedor `litellm`, inyectadas desde
`.env` y referenciadas en YAML como `os.environ/NOMBRE`. Nunca en n8n, nunca en nginx, **jamás** en
el navegador. `.env` está en `.gitignore`; se versiona solo `.env.example`.

### 4.4 Alternativa local: MiniCPM5-2B (evaluada el 2026-09-10)

Disponible como alias **`local-minicpm`** en ambos perfiles. **No** es el modelo por
defecto ni entra en los *fallbacks*: se pide por su nombre, igual que `local-qwen`.

```bash
make pull-models                       # lo descarga junto al resto (1,6 GB)
curl … -d '{"model":"local-minicpm", …}'
```

`openbmb/MiniCPM5-2B`, Apache-2.0, GGUF oficial `Q4_K_M`. No está en la biblioteca de
Ollama; se descarga de Hugging Face (`hf.co/openbmb/MiniCPM5-2B-GGUF:Q4_K_M`). La
arquitectura declarada es **Llama estándar**, así que Ollama lo ejecuta sin soporte
nuevo — es la razón por la que integrarlo costó una entrada de YAML y no un parche.

**Lo que se midió en esta máquina** (M4 Max, Ollama 0.34.0, `temperature` 0.3):

| | MiniCPM5-2B | qwen2.5:3b | qwen2.5:7b |
|---|---|---|---|
| Tamaño en disco | 1,6 GB | 1,9 GB | 4,7 GB |
| Velocidad bruta | 187 tok/s | 150 tok/s | 91 tok/s |
| Tokens para una respuesta de una línea | **280** | 20 | 39 |
| Argumentos de herramienta correctos (3 intentos) | 3/3 | 3/3 | 3/3 |
| Saludo sin llamar a la herramienta | sí | — | sí |

**Es un modelo de razonamiento.** Emite un bloque de pensamiento antes de responder
—`thinking` en Ollama, `reasoning_content` al salir de LiteLLM— y ahí se va la
diferencia entre 280 tokens y 20. La velocidad bruta engaña: es el más rápido por
token y aun así no es el más rápido por respuesta. En el bucle de herramientas, que
llega a `TOOLS_MAX_ITER=3` vueltas, ese coste se multiplica por vuelta.

Tres cosas comprobadas que conviene no olvidar:

1. **El orquestador ya lo tolera.** Lee solo `content` (app.py §551-554), así que el
   razonamiento no se le enseña al usuario. Sí se reenvía dentro del historial
   (`payload["messages"].append(mensaje)`), lo cual hoy es inofensivo pero es gasto
   de contexto que nadie pidió.
2. **Devolvió contenido vacío** ante una entrada ambigua ("Tigan, ¿lo tienen?")
   donde qwen pidió aclaración. El orquestador lo cubre con un 502 (app.py §641),
   así que el usuario ve un error, no un mensaje en blanco — pero es un error.
3. **Traduce los argumentos si el parámetro no lleva `description`.** Sin ella pidió
   `color: "blue"` para "en azul", lo que contra un catálogo en español no encuentra
   nada. Las herramientas reales llevan `enum` y descripción, y ahí acertó 3/3: es un
   argumento a favor de no aflojar nunca esos esquemas, no un defecto del modelo.

**Recomendación.** Vale como alternativa y como red: pesa un tercio que el 7B y
razona mejor de lo que su tamaño sugiere. **No** conviene ascenderlo a `chat-default`
sin medir antes la latencia extremo a extremo del bucle de herramientas —que es lo
que nota el usuario— y sin cerrar C-d, la curva de herramientas que sigue sin medirse.
Donde encaja hoy es en `chat-fast`, si alguna vez se quiere una tarea local que
agradezca criterio por encima de velocidad.

### 4.5 La curva de herramientas, medida (2026-09-11)

`make medir-herramientas` sustituye la observación «6 sí, 8 no» que este plan
arrastraba. Era **una** observación suelta, hecha de pasada y confundida con otro
fallo, y condicionaba decisiones reales: cuántos dominios caben en un cliente, si
se puede añadir un vertical sin partir el bot.

Medido con `qwen2.5:7b-instruct`, el prompt de sistema real y 5 repeticiones por
caso. Los señuelos son plausibles para una agencia (seguros, taller, placas…);
con señuelos absurdos la curva saldría plana y falsa.

| herramientas | aciertos | llama a la que no era | no llama | latencia |
|---|---|---|---|---|
| 2 | 82 % | 0 | 7 | 0,6 s |
| 4 | 75 % | 0 | 10 | 0,6 s |
| 6 *(producción)* | 75 % | 0 | 10 | 0,6 s |
| 8 | 80 % | 0 | 8 | 0,6 s |
| 12 | 75 % | 0 | 10 | 0,7 s |
| 16 | 62 % | 0 | 15 | 0,7 s |

**La conclusión no es la que esperábamos.** No hay un acantilado entre 6 y 8: la
curva es casi plana hasta 12 y solo se hunde a 16. Lo que decide el acierto no es
**cuántas** herramientas hay, sino **cuál** y **cómo está redactada la pregunta**:

| caso | 2 | 4 | 6 | 8 | 12 | 16 |
|---|---|---|---|---|---|---|
| «¿Tienen el Tiguan Highline en azul?» | 5 | 5 | 5 | 5 | 5 | 5 |
| «¿Cuántos Polo les quedan?» | 5 | 5 | 5 | 5 | 5 | 5 |
| «¿Qué trae el Taos Comfortline?» | 5 | 5 | 5 | 5 | 5 | 5 |
| «Quiero agendar una cita **para ver un coche**» | 0 | 0 | 0 | 0 | 0 | 0 |
| «¿Cuánto dura la garantía?» | 5 | 2 | 5 | 5 | 5 | 0 |
| «¿Cuál es el enganche mínimo para financiar?» | 2 | 0 | 0 | 2 | 0 | 0 |
| «Hola, buenos días» *(ninguna)* | 5 | 5 | 5 | 5 | 5 | 5 |

Tres cosas que esto enseña y el número agregado escondía:

1. **El fallo es siempre por omisión, nunca por confusión.** Cero veces en toda la
   medición eligió la herramienta equivocada. Cuando falla, no llama. Eso descarta
   «se lía con tantas opciones» y apunta a otra cosa: no reconoce que la pregunta
   pide consultar.

2. **El catálogo es sólido y las políticas no.** `buscar_catalogo` y `ficha_item`
   aciertan 5/5 con 16 herramientas encima. `consultar_politica` falla con **dos**.
   Su descripción menciona «financiamiento» explícitamente y aun así el enganche no
   la dispara: el problema está en la redacción de la herramienta, no en la
   cantidad.

3. **Los saludos nunca provocan una llamada.** 5/5 en todos los tamaños. La guarda
   contra llamar de más funciona y no hace falta tocarla.

> **Qué mide y qué no.** Mide la elección del **modelo**, no el comportamiento de
> punta a punta. El orquestador tiene atajos deterministas (`ACCIONES_DIRECTAS`)
> para las frases exactas de sus botones: «quiero agendar una cita» no llega al
> modelo. Por eso ese caso sale 0/5 aquí y funciona en el chat — y por eso
> «quiero agendar una cita **para ver un coche**», que no coincide con el atajo,
> sí falla de verdad. Es el caso C-f.

**Consecuencia para la Fase 21 (multi-cliente):** el temor de que añadir dominios
rompiera el bot no se sostiene hasta ~12 herramientas. Lo que sí hay que cuidar es
la redacción de cada herramienta nueva, y volver a pasar esta medida después.

---

## 5. Contratos

### 5.1 API de chat (lo que consume el widget)

```
POST /api/chat
Content-Type: application/json
Origin: <origen del sitio anfitrión>

{
  "sessionId": "5f3c…",            // uuid v4 generado por el widget, persistido en localStorage
  "message": "¿Cuál es su horario?",
  "meta": {                         // opcional, para contexto y analítica
    "url": "https://cliente.com/precios",
    "locale": "es-MX",
    "referrer": "…"
  }
}
```

Respuesta `200`:

```json
{
  "sessionId": "5f3c…",
  "reply": "Abrimos de lunes a viernes…",
  "model": "chat-default",
  "finishReason": "stop",
  "usage": { "promptTokens": 312, "completionTokens": 48 }
}
```

Errores: `400` payload inválido, `413` mensaje demasiado largo, `429` rate-limit,
`502` fallo aguas abajo, `504` timeout. Cuerpo de error uniforme:

```json
{ "error": { "code": "rate_limited", "message": "Demasiadas peticiones, intenta en un minuto." } }
```

Variante de streaming (Fase 8): `POST /api/chat/stream` → `Content-Type: text/event-stream`,
eventos `data: {"delta":"texto"}` y cierre con `data: [DONE]`.

### 5.2 Embed del widget (lo que copia el dueño de la web)

```html
<script
  src="http://localhost:8011/widget/chat-widget.js"
  data-api="http://localhost:8011/api"
  data-title="Asistente"
  data-subtitle="Responde en segundos"
  data-color="#2563eb"
  data-position="bottom-right"
  data-greeting="Hola 👋 ¿en qué te ayudo?"
  data-stream="false"
  defer></script>
```

Requisitos del widget:

- Una sola etiqueta `<script>`, sin CSS externo, sin dependencias, sin build obligatorio.
- Todo el DOM dentro de un **Shadow DOM** para que el CSS del sitio anfitrión no lo rompa (ni al revés).
- `sessionId` en `localStorage` bajo `chatbot.sessionId`; historial visual en `sessionStorage`.
- Accesible: `role="dialog"`, foco atrapado al abrir, `aria-live="polite"` en la lista de mensajes,
  cierre con `Esc`.
- Responsive: panel flotante en escritorio, hoja a pantalla completa por debajo de 480 px.
- Degradación: si `/api/chat` falla, muestra mensaje de error y botón de reintento; nunca deja el
  spinner colgado.
- Tamaño objetivo: **< 30 KB** sin comprimir (25 KB hasta la Fase 15, que añadió las opciones pulsables).

### 5.3 Contrato interno nginx → n8n

`/api/chat` → `http://n8n:5678/webhook/chat`
`/api/chat/stream` → `http://n8n:5678/webhook/chat-stream`

nginx reenvía el cuerpo tal cual y añade `X-Request-Id`, `X-Forwarded-For`, `X-Origin-Site`.

---

## 6. Estructura de carpetas

> Actualizada el **2026-09-10**. La versión original describía el objetivo de la
> Fase 1; esto es lo que hay de verdad tras diecinueve fases.

```
Chatbot/
├── .env                          # NO versionar: contiene todas las contraseñas
├── .env.example
├── .gitignore
├── Makefile                      # up, down, smoke, test, panel, agencia-up…
├── README.md
├── docker-compose.yml            # 12 servicios, perfiles: agencia · test
├── docker-compose.ollama.yml     # overlay del perfil ollama-container
├── docs/
│   ├── PLAN.md                   # este documento: qué se construyó y por qué
│   ├── DEPLOY.md                 # cómo replicarlo en otro entorno
│   ├── PENDIENTE.md              # qué queda y qué mejoraría
│   ├── RUNBOOK.md                # operación diaria
│   ├── API.md                    # contrato de /api/chat
│   ├── SECURITY.md               # auditoría, arreglos y riesgos aceptados
│   ├── TESTS.md                  # qué cubre cada prueba y qué no
│   ├── STREAMING.md              # SSE: preparado, no activado
│   ├── guia.html                 # guía publicada
│   └── politicas/*.md            # corpus del RAG (editable desde el panel)
├── scripts/
│   ├── bootstrap.sh              # de cero a chat funcionando
│   ├── preflight.sh · migrate.sh · agencia-seed.sh
│   ├── pull-models.sh · switch-profile.sh · gen-origins.sh · build-widget.sh
│   ├── backup.sh · restore.sh
│   ├── console.sh                # make chats/chat/errors/trace
│   ├── smoke-test.sh             # 17 comprobaciones end-to-end
│   └── lib.sh                    # utilidades compartidas
└── services/
    ├── orchestrator/             # /api/chat: memoria, bucle de herramientas, guardas
    │   └── tools/                # catalogo · citas · politicas
    ├── catalogo/                 # qué se ofrece y qué unidades hay (Fase 19)
    ├── appointments/             # citas: horarios, anti doble-booking
    ├── policies/                 # RAG con pgvector
    ├── admin/                    # panel: 9 pantallas, usuarios, auditoría
    │   └── templates/ · static/
    ├── tester/                   # 131 pruebas (perfil "test", bajo demanda)
    ├── agencia-db/initdb/        # 3 bases del negocio, un rol cada una
    ├── postgres/                 # esquema del chat + initdb
    ├── litellm/                  # config.local.yaml · config.cloud.yaml
    ├── nginx/templates/          # edge: CORS, rate-limit, cabeceras
    ├── demo-site/public/         # página de prueba
    └── widget/src|dist/          # widget embebible
```

---

## 7. Variables de entorno (`.env.example` completo)

```dotenv
# ─── General ────────────────────────────────────────────────────────────────
COMPOSE_PROJECT_NAME=chatbot
TZ=America/Mexico_City
GENERIC_TIMEZONE=America/Mexico_City
PUBLIC_PORT=8011
PUBLIC_BASE_URL=http://localhost:8011

# ─── Escenario de inteligencia ──────────────────────────────────────────────
LLM_PROFILE=local                 # local | cloud

# ─── Ollama ─────────────────────────────────────────────────────────────────
OLLAMA_MODE=host                  # host | container
OLLAMA_BASE_URL=http://host.docker.internal:11434   # container → http://ollama:11434
OLLAMA_CHAT_MODEL=qwen2.5:7b-instruct
OLLAMA_FAST_MODEL=gemma3:4b
OLLAMA_EMBED_MODEL=nomic-embed-text

# ─── LiteLLM ────────────────────────────────────────────────────────────────
LITELLM_MASTER_KEY=sk-cambiar-esto-por-algo-largo
LITELLM_SALT_KEY=cambiar-esto-tambien
LITELLM_PORT=4000
LITELLM_LOG=INFO

# Claves de proveedores de nube (dejar vacías las que no se usen)
ANTHROPIC_API_KEY=
GEMINI_API_KEY=
OPENAI_API_KEY=
OPENROUTER_API_KEY=
OPENROUTER_SITE_URL=http://localhost:8011
OPENROUTER_APP_NAME=chatbot-local

# Modelo por defecto en el perfil cloud (id real del proveedor)
CLOUD_CHAT_MODEL=openrouter/anthropic/claude-sonnet-4.5
CLOUD_FAST_MODEL=openrouter/google/gemini-2.5-flash
CLOUD_SMART_MODEL=openrouter/anthropic/claude-opus-4.1

# ─── n8n ────────────────────────────────────────────────────────────────────
N8N_HOST=localhost
N8N_PORT=5678
N8N_PROTOCOL=http
N8N_EDITOR_BASE_URL=http://localhost:5678
WEBHOOK_URL=http://localhost:5678/
N8N_ENCRYPTION_KEY=cambiar-por-32-chars-o-mas
N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=true
N8N_DIAGNOSTICS_ENABLED=false
N8N_PERSONALIZATION_ENABLED=false
N8N_LOG_LEVEL=info

# ─── Postgres ───────────────────────────────────────────────────────────────
POSTGRES_USER=postgres
POSTGRES_PASSWORD=cambiar
POSTGRES_DB=postgres
N8N_DB_NAME=n8n
N8N_DB_USER=n8n
N8N_DB_PASSWORD=cambiar
LITELLM_DB_NAME=litellm
LITELLM_DB_USER=litellm
LITELLM_DB_PASSWORD=cambiar
CHATBOT_DB_NAME=chatbot
CHATBOT_DB_USER=chatbot
CHATBOT_DB_PASSWORD=cambiar

# ─── Redis ──────────────────────────────────────────────────────────────────
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_PASSWORD=

# ─── Seguridad del edge ─────────────────────────────────────────────────────
ALLOWED_ORIGINS=http://localhost:8011,http://127.0.0.1:8011
CHAT_RATE_LIMIT=20r/m
CHAT_MAX_BODY=16k
```

> **Regla para todos los agentes:** si una fase necesita una variable nueva, se añade a
> `.env.example` **y** se documenta en esta tabla en el mismo commit. Nunca se hardcodea un valor
> que difiera entre entornos.

---

## 8. Plan por fases

Convención de cada fase: **Objetivo · Entradas · Archivos · Contenido clave · Aceptación · No tocar.**
Un agente termina su fase solo cuando **todos** los criterios de aceptación pasan ejecutados por él.
Si un criterio no pasa, la fase queda abierta y se documenta el bloqueo en `docs/RUNBOOK.md`.

---

### Fase 0 — Preflight del entorno

**Objetivo.** Confirmar que la máquina puede correr el stack, antes de escribir nada.

**Archivos.** `scripts/preflight.sh`

**Contenido clave.** El script comprueba e imprime un informe:

1. `docker version` y `docker compose version` responden (OrbStack activo).
2. `docker context show` → confirma que el contexto apunta a OrbStack.
3. El puerto **8011** está libre: `lsof -nP -iTCP:8011 -sTCP:LISTEN` no devuelve nada.
   Igual para 5678 y 4000.
4. Espacio libre en disco ≥ 30 GB (`df -h /`).
5. Ollama nativo: `command -v ollama` y `curl -sf http://localhost:11434/api/tags`.
   Si falta, imprime la instrucción `brew install ollama && brew services start ollama`.
6. **Ollama accesible desde contenedores** — este es el punto que más falla. Por defecto Ollama
   escucha en `127.0.0.1` y los contenedores no lo alcanzan. Verificar y, si hace falta, indicar:
   ```bash
   launchctl setenv OLLAMA_HOST "0.0.0.0:11434"
   brew services restart ollama
   ```
   Comprobación desde dentro de Docker:
   ```bash
   docker run --rm curlimages/curl:latest -sf http://host.docker.internal:11434/api/tags
   ```
7. Conectividad saliente a los proveedores de nube que se vayan a usar (un `curl -I` a cada host).

**Aceptación.**
- `bash scripts/preflight.sh` termina con código 0 y una línea `PREFLIGHT OK`.
- El paso 6 devuelve JSON con la lista de modelos, ejecutado **desde un contenedor**.

**No tocar.** Nada más del repo.

---

### Fase 1 — Esqueleto del repositorio

**Objetivo.** Dejar el árbol de carpetas, la configuración base y los atajos de operación.

**Archivos.** `.gitignore`, `.env.example`, `.env` (copiado del ejemplo con secretos generados),
`README.md`, `Makefile`, y todos los directorios vacíos de la sección 6 con un `.gitkeep`.

**Contenido clave.**

- `.gitignore` incluye como mínimo: `.env`, `services/widget/dist/*.map`, `*.log`, `.DS_Store`,
  `n8n/workflows/*.local.json`.
- `.env.example` **exactamente** el bloque de la sección 7.
- Generar secretos reales en `.env` (no dejar los `cambiar`):
  ```bash
  openssl rand -hex 32   # N8N_ENCRYPTION_KEY, LITELLM_SALT_KEY, contraseñas
  echo "sk-$(openssl rand -hex 24)"   # LITELLM_MASTER_KEY
  ```
- `Makefile` con objetivos: `up`, `down`, `restart`, `logs`, `ps`, `preflight`, `pull-models`,
  `switch-local`, `switch-cloud`, `import-workflows`, `smoke`, `clean`.
  Todos los objetivos usan `docker compose --env-file .env`.
- `README.md`: qué es, cómo arrancar en 5 líneas, dónde está el plan.

**Aceptación.**
- `make` sin argumentos imprime la lista de objetivos con su descripción.
- `test -f .env && ! grep -q 'cambiar' .env` pasa.
- `git status --porcelain` no muestra `.env` como no-ignorado.

**No tocar.** Ningún `docker-compose.yml` todavía.

---

### Fase 2 — Capa de datos: Postgres y Redis

**Objetivo.** Los dos servicios de estado, sanos y con las bases creadas.

**Archivos.** `docker-compose.yml` (primera versión, solo estos dos servicios y la red/volúmenes),
`services/postgres/initdb/01-databases.sh`.

**Contenido clave.**

- Red `chatnet` (bridge) y volúmenes `pgdata`, `redisdata` declarados.
- `postgres:17-alpine`, sin publicar puerto por defecto (dejar comentada la línea
  `127.0.0.1:5432:5432` para depuración).
- `01-databases.sh` crea las tres bases y sus usuarios a partir de las variables del `.env`:
  `n8n`, `litellm`, `chatbot`. Debe ser **idempotente** (`IF NOT EXISTS` o comprobación previa),
  porque solo corre en el primer arranque del volumen pero se re-ejecuta si se recrea.
- Healthchecks obligatorios:
  ```yaml
  postgres:
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}"]
      interval: 10s
      timeout: 5s
      retries: 10
  redis:
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 3s
      retries: 10
  ```
- Redis con persistencia AOF: `command: ["redis-server", "--appendonly", "yes"]`.
- `restart: unless-stopped` en ambos.

**Aceptación.**
- `docker compose up -d postgres redis` deja ambos en estado `healthy` (`docker compose ps`).
- `docker compose exec -T postgres psql -U postgres -lqt | cut -d\| -f1` lista `n8n`, `litellm`, `chatbot`.
- `docker compose exec -T redis redis-cli ping` → `PONG`.
- `docker compose down && docker compose up -d postgres` conserva las bases (el volumen persiste).

**No tocar.** nginx, n8n, litellm.

---

### Fase 3 — n8n sobre Postgres

**Objetivo.** n8n corriendo, persistente, con el editor accesible solo desde el Mac.

**Archivos.** `docker-compose.yml` (añadir servicio `n8n`), volumen `n8n_data`.

**Contenido clave.**

- Imagen **fijada**: `n8nio/n8n:2.37.10` (o el `stable` vigente; documentar cuál se fijó y por qué).
- Publicar **solo en loopback**: `ports: ["127.0.0.1:5678:5678"]`.
- Variables:
  ```
  DB_TYPE=postgresdb
  DB_POSTGRESDB_HOST=postgres
  DB_POSTGRESDB_PORT=5432
  DB_POSTGRESDB_DATABASE=${N8N_DB_NAME}
  DB_POSTGRESDB_USER=${N8N_DB_USER}
  DB_POSTGRESDB_PASSWORD=${N8N_DB_PASSWORD}
  DB_POSTGRESDB_SCHEMA=public
  N8N_HOST / N8N_PORT / N8N_PROTOCOL / N8N_EDITOR_BASE_URL / WEBHOOK_URL
  N8N_ENCRYPTION_KEY=${N8N_ENCRYPTION_KEY}
  N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=true
  N8N_DIAGNOSTICS_ENABLED=false
  N8N_PERSONALIZATION_ENABLED=false
  GENERIC_TIMEZONE / TZ
  ```
- `depends_on: postgres: condition: service_healthy`.
- Volumen `n8n_data:/home/node/.n8n`.
- Healthcheck contra `http://127.0.0.1:5678/healthz`.
- **Nota de versión:** en n8n 2.x `N8N_RUNNERS_ENABLED` está obsoleto (los task runners son el
  comportamiento por defecto). No añadirlo salvo que la versión fijada lo pida en el arranque.
- Si algún nodo de código necesita leer variables de entorno, habrá que poner
  `N8N_BLOCK_ENV_ACCESS_IN_NODE=false`. No activarlo preventivamente.

**Aceptación.**
- `curl -sf http://127.0.0.1:5678/healthz` → 200.
- El editor carga en el navegador y permite crear la cuenta *owner* local.
- `docker compose exec -T postgres psql -U ${N8N_DB_USER} -d n8n -c '\dt'` muestra tablas de n8n.
- `docker compose restart n8n` conserva la cuenta y las credenciales (prueba de que
  `N8N_ENCRYPTION_KEY` es fija y el volumen persiste).
- `curl -sf http://<IP-LAN-del-Mac>:5678/` **falla** (confirma que no está expuesto a la red).

**No tocar.** nginx, widget, litellm.

---

### Fase 4 — Gateway LiteLLM y los dos escenarios

**Objetivo.** El corazón de la flexibilidad. Un endpoint OpenAI-compatible que sirve
`chat-default`, `chat-fast` y `chat-smart` en ambos escenarios.

**Archivos.** `docker-compose.yml` (servicio `litellm`), `docker-compose.ollama.yml`,
`services/litellm/config.local.yaml`, `services/litellm/config.cloud.yaml`,
`scripts/pull-models.sh`, `scripts/switch-profile.sh`.

**Contenido clave.**

Servicio en Compose:

```yaml
litellm:
  image: ghcr.io/berriai/litellm:main-stable   # fijar a una versión concreta y anotarla
  command: ["--config", "/app/config/config.${LLM_PROFILE}.yaml", "--port", "${LITELLM_PORT}"]
  volumes:
    - ./services/litellm:/app/config:ro
  environment:
    LITELLM_MASTER_KEY: ${LITELLM_MASTER_KEY}
    LITELLM_SALT_KEY: ${LITELLM_SALT_KEY}
    DATABASE_URL: postgresql://${LITELLM_DB_USER}:${LITELLM_DB_PASSWORD}@postgres:5432/${LITELLM_DB_NAME}
    STORE_MODEL_IN_DB: "True"
    REDIS_HOST: ${REDIS_HOST}
    REDIS_PORT: ${REDIS_PORT}
    OLLAMA_BASE_URL: ${OLLAMA_BASE_URL}
    ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY}
    GEMINI_API_KEY: ${GEMINI_API_KEY}
    OPENAI_API_KEY: ${OPENAI_API_KEY}
    OPENROUTER_API_KEY: ${OPENROUTER_API_KEY}
    OR_SITE_URL: ${OPENROUTER_SITE_URL}
    OR_APP_NAME: ${OPENROUTER_APP_NAME}
    CLOUD_CHAT_MODEL: ${CLOUD_CHAT_MODEL}
    CLOUD_FAST_MODEL: ${CLOUD_FAST_MODEL}
    CLOUD_SMART_MODEL: ${CLOUD_SMART_MODEL}
  extra_hosts:
    - "host.docker.internal:host-gateway"
  ports: ["127.0.0.1:${LITELLM_PORT}:${LITELLM_PORT}"]
  depends_on:
    postgres: { condition: service_healthy }
    redis:    { condition: service_healthy }
```

`config.local.yaml` (esqueleto; el catálogo completo va en **ambos** archivos):

```yaml
model_list:
  # ── Escenario A: local ────────────────────────────────────────────
  - model_name: chat-default
    litellm_params:
      model: ollama_chat/qwen2.5:7b-instruct
      api_base: os.environ/OLLAMA_BASE_URL
  - model_name: chat-fast
    litellm_params:
      model: ollama_chat/gemma3:4b
      api_base: os.environ/OLLAMA_BASE_URL
  - model_name: chat-smart
    litellm_params:
      model: ollama_chat/qwen2.5:7b-instruct
      api_base: os.environ/OLLAMA_BASE_URL

  # ── Catálogo explícito, disponible en cualquier perfil ────────────
  - model_name: local-qwen
    litellm_params: { model: ollama_chat/qwen2.5:7b-instruct, api_base: os.environ/OLLAMA_BASE_URL }
  - model_name: local-small
    litellm_params: { model: ollama_chat/gemma3:4b, api_base: os.environ/OLLAMA_BASE_URL }

  # ── Comodines de nube (permiten pedir cualquier id del proveedor) ──
  - model_name: "anthropic/*"
    litellm_params: { model: "anthropic/*", api_key: os.environ/ANTHROPIC_API_KEY }
  - model_name: "gemini/*"
    litellm_params: { model: "gemini/*", api_key: os.environ/GEMINI_API_KEY }
  - model_name: "openai/*"
    litellm_params: { model: "openai/*", api_key: os.environ/OPENAI_API_KEY }
  - model_name: "openrouter/*"
    litellm_params: { model: "openrouter/*", api_key: os.environ/OPENROUTER_API_KEY }

litellm_settings:
  drop_params: true          # tolera parámetros que el proveedor destino no soporta
  request_timeout: 120
  num_retries: 2
  cache: true
  cache_params:
    type: redis
    host: os.environ/REDIS_HOST
    port: os.environ/REDIS_PORT
    ttl: 600
  fallbacks:
    - chat-default: ["local-small"]   # en cloud.yaml: ["local-qwen"]

general_settings:
  master_key: os.environ/LITELLM_MASTER_KEY
```

`config.cloud.yaml` es el mismo archivo cambiando **solo** las tres entradas `chat-*`:

```yaml
  - model_name: chat-default
    litellm_params:
      model: os.environ/CLOUD_CHAT_MODEL
      api_key: os.environ/OPENROUTER_API_KEY
```

> **Verificación obligatoria de esta fase.** `os.environ/` está documentado para `api_key` y
> `api_base`; su soporte en el campo `model` debe **comprobarse**, no asumirse. El agente prueba
> `os.environ/CLOUD_CHAT_MODEL`; si LiteLLM arranca y `/v1/chat/completions` responde, se queda.
> Si no resuelve, se sustituye por el id literal en el YAML y `scripts/switch-profile.sh` pasa a
> editar esa línea con `sed`. En cualquiera de los dos casos, **documentar en `docs/RUNBOOK.md`
> cuál de los dos mecanismos quedó activo.**

`scripts/pull-models.sh`: descarga `OLLAMA_CHAT_MODEL`, `OLLAMA_FAST_MODEL` y `OLLAMA_EMBED_MODEL`,
detectando `OLLAMA_MODE` (`ollama pull` en el host, o `docker compose exec ollama ollama pull`).

`docker-compose.ollama.yml`: overlay con el servicio `ollama` bajo `profiles: ["ollama-container"]`,
volumen `ollama_models`, healthcheck contra `/api/tags`. Se activa con
`docker compose -f docker-compose.yml -f docker-compose.ollama.yml --profile ollama-container up -d`.

**Aceptación.** Todas ejecutadas con `LLM_PROFILE=local` y repetidas con `LLM_PROFILE=cloud`:

1. `curl -sf http://127.0.0.1:4000/health/liveliness` → 200.
2. ```bash
   curl -s http://127.0.0.1:4000/v1/models -H "Authorization: Bearer $LITELLM_MASTER_KEY" | jq -r '.data[].id'
   ```
   incluye `chat-default`, `chat-fast`, `chat-smart`.
3. ```bash
   curl -s http://127.0.0.1:4000/v1/chat/completions \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d '{"model":"chat-default","messages":[{"role":"user","content":"Responde solo con la palabra: listo"}]}' \
     | jq -r '.choices[0].message.content'
   ```
   devuelve texto no vacío en **ambos** perfiles.
4. Streaming del gateway: la misma llamada con `"stream":true` y `curl -N` emite varios chunks.
5. **La prueba de flexibilidad:** cambiar `LLM_PROFILE` en `.env`, recrear solo `litellm`, y
   comprobar que el criterio 3 sigue pasando **sin haber tocado ningún otro servicio ni archivo**.
6. Fallback: con `LLM_PROFILE=cloud` y `OPENROUTER_API_KEY` vacía a propósito, la petición a
   `chat-default` **igual responde** (cayó al modelo local). Restaurar la clave después.
7. Latencia local razonable: primera respuesta de `chat-default` en modo `host` < 5 s;
   si tarda > 30 s, casi seguro Ollama está en CPU → revisar Fase 0 punto 6.

**No tocar.** nginx, widget, workflows.

---

### Fase 5 — Edge nginx y página de prueba

**Objetivo.** El puerto 8011 sirve la demo y expone `/api/chat` con CORS y rate-limit.

**Archivos.** `docker-compose.yml` (servicios `nginx` y `demo-site`),
`services/nginx/nginx.conf`, `services/nginx/templates/default.conf.template`,
`services/demo-site/public/index.html`, `services/demo-site/public/styles.css`.

**Contenido clave.**

- `nginx` publica `"${PUBLIC_PORT}:80"`. Es el **único** servicio con puerto en `0.0.0.0`.
- Se usa la sustitución de plantillas de la imagen oficial: los archivos en `/etc/nginx/templates`
  con extensión `.template` se procesan con `envsubst` al arrancar. Declarar explícitamente
  `NGINX_ENVSUBST_OUTPUT_DIR=/etc/nginx/conf.d` y la lista de variables a sustituir.
- Rutas:
  | Ruta | Destino |
  |---|---|
  | `/` | `proxy_pass http://demo-site:80` |
  | `/widget/` | `alias /usr/share/nginx/html/widget/` (bind a `services/widget/dist`) |
  | `/api/chat` | `proxy_pass http://n8n:5678/webhook/chat` |
  | `/api/chat/stream` | `proxy_pass http://n8n:5678/webhook/chat-stream` |
  | `/healthz` | `return 200 'ok'` |
- **CORS con allowlist** (nunca `*` junto a credenciales). Patrón con `map`:
  ```nginx
  map $http_origin $cors_origin {
      default "";
      include /etc/nginx/conf.d/allowed_origins.map;   # generado desde ALLOWED_ORIGINS
  }
  ```
  El archivo `allowed_origins.map` lo genera un pequeño script en
  `/docker-entrypoint.d/10-origins.sh` (la imagen oficial ejecuta todo lo que hay en ese
  directorio antes de arrancar nginx): parte `ALLOWED_ORIGINS` por comas y escribe una línea
  `"<origen>" $http_origin;` por cada uno. Debe ser idempotente y tolerar la variable vacía.
  En el `location /api/`:
  ```nginx
  add_header Access-Control-Allow-Origin  $cors_origin always;
  add_header Access-Control-Allow-Headers "Content-Type" always;
  add_header Access-Control-Allow-Methods "POST, OPTIONS" always;
  add_header Vary Origin always;
  if ($request_method = OPTIONS) { return 204; }
  ```
- **Rate limit**: `limit_req_zone $binary_remote_addr zone=chat:10m rate=${CHAT_RATE_LIMIT};`
  y en el location `limit_req zone=chat burst=10 nodelay;` con `limit_req_status 429;`.
- `client_max_body_size ${CHAT_MAX_BODY};`
- Timeouts hacia n8n: `proxy_read_timeout 120s; proxy_send_timeout 120s;`
- Cabeceras: `X-Request-Id $request_id`, `X-Forwarded-For`, `X-Forwarded-Proto`, `X-Origin-Site $http_origin`.
- Ocultar versión: `server_tokens off;`
- Formato de log JSON con `$request_id`, `$status`, `$request_time`, `$http_origin`.

- `demo-site`: `nginx:1.27-alpine` sirviendo `public/` en solo lectura. La página es
  **deliberadamente básica pero presentable**: cabecera, dos o tres secciones de texto de relleno,
  un pie, tipografía del sistema, y un contenedor claramente marcado donde en la Fase 6 se pegará
  la etiqueta `<script>` del widget. Debe verse bien en móvil y respetar `prefers-color-scheme`.

**Aceptación.**
- `curl -sf http://localhost:8011/healthz` → `ok`.
- `curl -s http://localhost:8011/ | grep -qi '<html'` pasa.
- Preflight CORS desde origen permitido devuelve 204 con la cabecera correcta:
  ```bash
  curl -si -X OPTIONS http://localhost:8011/api/chat \
    -H 'Origin: http://localhost:8011' -H 'Access-Control-Request-Method: POST' \
    | grep -i 'access-control-allow-origin'
  ```
- El mismo preflight con `Origin: https://sitio-no-permitido.com` **no** devuelve
  `Access-Control-Allow-Origin`.
- Rate-limit activo: 30 POST seguidos a `/api/chat` producen al menos un `429`.
- `docker compose exec nginx nginx -t` → `syntax is ok`.
- Ningún puerto salvo 8011 escucha en `0.0.0.0`: `docker compose ps --format json` lo confirma.

**No tocar.** `services/litellm/*`, workflows de n8n.

---

### Fase 6 — Widget embebible

**Objetivo.** Una etiqueta `<script>` que pinta un chat funcional en cualquier web.

**Archivos.** `services/widget/src/chat-widget.js`, `services/widget/dist/chat-widget.js`,
y el `<script>` insertado en `services/demo-site/public/index.html`.

**Contenido clave.**

- Un solo archivo JS, sin dependencias, sin framework, IIFE, `defer`.
- Lee su configuración de los `data-*` del propio `<script>` (`document.currentScript`), con
  valores por defecto sensatos. Todos los atributos de la sección 5.2 deben funcionar.
- Crea un `<div>` host + `attachShadow({mode:'open'})` e inyecta el CSS **dentro** del shadow.
  Ninguna regla CSS ni clase global debe escapar al documento anfitrión.
- Estado: `sessionId` (uuid v4, `crypto.randomUUID()`) persistido en `localStorage`;
  mensajes de la sesión visual en `sessionStorage` para sobrevivir a un refresh.
- Envío: `fetch(api + '/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body})`.
  **Sin credenciales, sin cookies, sin claves.** `AbortController` con timeout de 60 s.
- UI mínima obligatoria: burbuja flotante con badge, panel con cabecera (título, subtítulo, botón
  cerrar), lista de mensajes con burbujas usuario/bot, indicador "escribiendo…", textarea que crece,
  envío con Enter y salto de línea con Shift+Enter, botón enviar deshabilitado mientras hay una
  petición en vuelo.
- Accesibilidad: `role="dialog"` + `aria-modal`, trampa de foco, `Esc` cierra, `aria-live="polite"`
  en la lista, contraste AA, `prefers-reduced-motion` respetado.
- Responsive: panel 380×560 en escritorio; a pantalla completa por debajo de 480 px.
- Tema: color primario desde `data-color`; el resto de la paleta se deriva de él. Soporte de
  `prefers-color-scheme: dark`.
- Errores: mensaje claro en la conversación + botón "Reintentar". Distinguir 429 ("demasiadas
  peticiones") de 5xx ("problema del servidor").
- Si `data-stream="true"`, usa `/api/chat/stream` (Fase 8); si esa ruta falla, cae automáticamente
  a `/api/chat`.
- API pública en `window.ChatWidget`: `.open()`, `.close()`, `.toggle()`, `.reset()`,
  `.send(texto)`, y un evento `chatwidget:message` en `document` para analítica del sitio anfitrión.
- `dist/` es por ahora una copia de `src/`. Si se añade minificado, debe ser un paso reproducible
  documentado en el `Makefile`; no comprometer un `dist` generado a mano.

**Aceptación.**
- La página de prueba en `http://localhost:8011/` muestra la burbuja tras cargar.
- Con el stack completo, escribir un mensaje devuelve una respuesta del bot en el panel.
- **Prueba de aislamiento:** añadir a la demo un CSS agresivo (`* { font-size: 40px !important;
  box-sizing: content-box; }`) y comprobar que el widget se ve igual. Quitarlo después.
- `document.querySelectorAll('style, link[rel=stylesheet]')` en el documento anfitrión **no**
  crece por culpa del widget (todo el CSS vive en el shadow root).
- Recargar la página conserva `sessionId` y el historial visible.
- Tamaño: `wc -c services/widget/dist/chat-widget.js` < 25600.
- Consola del navegador sin errores ni warnings del widget.
- Teclado: se puede abrir, escribir, enviar y cerrar sin usar el ratón.

**No tocar.** Configuración de nginx (salvo si falta el `location /widget/`, en cuyo caso avisar,
no improvisar), litellm, compose.

---

### Fase 7 — Workflow de n8n (el cerebro orquestado)

**Objetivo.** `/api/chat` responde de verdad, con memoria de conversación por `sessionId`.

**Archivos.** `n8n/workflows/chatbot.json`, `scripts/import-workflows.sh`.

**Contenido clave.**

Workflow `chatbot` con esta cadena:

1. **Webhook** — método `POST`, path `chat`, *Response Mode* = `Using Respond to Webhook node`.
2. **Validación** (nodo Code o Set) — comprueba que existen `sessionId` y `message`, recorta el
   mensaje a 4000 caracteres, normaliza `meta`. Si falta algo → rama de error con `400`.
3. **AI Agent** — prompt de sistema parametrizable, en español, con las reglas del asistente
   (tono, qué no responde, qué hacer si no sabe, longitud máxima).
4. **Modelo: nodo "OpenAI Chat Model"** apuntando al gateway. Credencial de tipo OpenAI con:
   - *Base URL*: `http://litellm:4000/v1`
   - *API Key*: el valor de `LITELLM_MASTER_KEY`
   - *Model*: **`chat-default`** escrito a mano (no elegido de la lista desplegable).
   Este es el único punto del workflow que toca al proveedor, y **nunca** cambia al cambiar de
   escenario. Es la razón de ser del gateway.
5. **Memoria: "Postgres Chat Memory"** — base `chatbot`, clave de sesión = `{{ $json.sessionId }}`,
   ventana de contexto 10 mensajes. (Alternativa aceptable: Redis Chat Memory; si se elige,
   documentar el porqué y el TTL.)
6. **Respond to Webhook** — devuelve exactamente el JSON del contrato 5.1.
7. **Rama de error** — un *Error Trigger* o `continueOnFail` que devuelve el cuerpo de error
   uniforme con `502`, y registra la ejecución.

`scripts/import-workflows.sh` importa el JSON en el contenedor:
```bash
docker compose exec -u node n8n n8n import:workflow --separate --input=/workflows/chatbot.json
```
(añadir el bind `./n8n/workflows:/workflows:ro` al servicio `n8n`).

> **Importante:** las credenciales **no** se exportan al JSON. El script debe recordar al operador
> que la credencial del gateway se crea una vez a mano en el editor, o dejar preparado un
> `import:credentials` con un archivo que **no** se versiona.

**Aceptación.**

1. End-to-end por el edge:
   ```bash
   curl -s http://localhost:8011/api/chat -H 'Content-Type: application/json' \
     -d '{"sessionId":"test-001","message":"Hola, ¿qué eres?"}' | jq
   ```
   devuelve 200 con `reply` no vacío y la forma exacta del contrato 5.1.
2. **Memoria:** segunda llamada con el mismo `sessionId` — `{"message":"¿Qué te acabo de preguntar?"}`
   — obtiene una respuesta que referencia el turno anterior. Con un `sessionId` distinto, no.
3. `docker compose exec -T postgres psql -U ${CHATBOT_DB_USER} -d chatbot -c '\dt'` muestra la tabla
   de historial y contiene filas para `test-001`.
4. Payload inválido (`{}`) → `400` con el cuerpo de error uniforme, no un stacktrace de n8n.
5. Mensaje de 50 000 caracteres → `413` o truncado limpio, nunca un 500.
6. **La prueba que cierra el círculo:** repetir el criterio 1 con `LLM_PROFILE=local` y con
   `LLM_PROFILE=cloud`. Debe pasar en ambos **sin abrir el editor de n8n ni una sola vez.**
7. El widget en la demo mantiene una conversación de 3 turnos coherente.

**No tocar.** El widget, nginx, la config de litellm.

---

### Fase 8 — Streaming SSE (opcional pero recomendada)

**Objetivo.** Que la respuesta aparezca token a token, como en cualquier chat moderno.

**Archivos.** Segundo workflow o segundo webhook `chat-stream` en `n8n/workflows/chatbot.json`,
ajustes en `services/nginx/templates/default.conf.template`, rama de streaming del widget.

**Contenido clave.**

- En n8n: trigger **Webhook** con *Response Mode* = **Streaming**, y el nodo AI Agent configurado
  para emitir en streaming. Ambas condiciones son necesarias: si el trigger está en streaming pero
  ningún nodo emite, el workflow no devuelve nada.
- En nginx, el `location /api/chat/stream` **debe** desactivar el buffering o no se verá nada:
  ```nginx
  proxy_http_version 1.1;
  proxy_set_header Connection '';
  proxy_buffering off;
  proxy_cache off;
  gzip off;
  chunked_transfer_encoding off;
  proxy_read_timeout 600s;
  add_header X-Accel-Buffering no always;
  ```
- En el widget: leer `response.body.getReader()` y decodificar por líneas `data: {...}`,
  concatenando `delta` en la burbuja del bot. Cierre con `data: [DONE]`.
- **Fallback obligatorio:** si la respuesta no es `text/event-stream`, o el primer chunk tarda más
  de 10 s, el widget reintenta en `/api/chat` no-streaming y lo registra en consola.

**Aceptación.**
- `curl -N -s http://localhost:8011/api/chat/stream -H 'Content-Type: application/json' -d '{"sessionId":"s1","message":"Cuenta del 1 al 20 despacio"}'`
  imprime la salida **de forma incremental** (verificar con marcas de tiempo, no a ojo:
  `| ts '[%.T]'` o un `awk` que imprima el reloj por línea).
- El primer chunk llega en < 2 s con el modelo local.
- Con `data-stream="true"` el widget muestra el texto creciendo.
- Con el endpoint de streaming caído a propósito, el widget responde igual vía `/api/chat`.

**No tocar.** El endpoint `/api/chat` no-streaming debe seguir funcionando idéntico.

---

### Fase 9 — Endurecimiento y operación

**Objetivo.** Que el stack sea seguro por defecto, observable y recuperable.

**Archivos.** `docker-compose.yml` (límites y políticas), `scripts/backup.sh`,
`scripts/restore.sh`, `docs/RUNBOOK.md`.

**Contenido clave.**

- **Superficie de red:** reconfirmar que solo el 8011 está en `0.0.0.0`. `n8n` y `litellm` en
  `127.0.0.1`; `postgres`, `redis` y `ollama` sin publicar.
- **Límites de recursos** por servicio (`deploy.resources.limits` o `mem_limit`/`cpus`), sobre todo
  para que Ollama contenerizado no ahogue al Mac.
- `restart: unless-stopped` en todos los servicios de larga vida.
- **Rotación de logs** en todos los servicios:
  ```yaml
  logging:
    driver: json-file
    options: { max-size: "10m", max-file: "3" }
  ```
- **Endurecimiento de contenedores** donde sea viable: `read_only: true` + `tmpfs` en `nginx` y
  `demo-site`, `security_opt: [no-new-privileges:true]`, `cap_drop: [ALL]`.
- **Higiene de secretos:** `grep -rn 'sk-\|api[_-]key' --include='*.yml' --include='*.yaml' --include='*.js' --include='*.html' .`
  no debe devolver ningún secreto real. Considerar `docker compose secrets` como mejora futura.
- **Presupuesto de gasto** en LiteLLM: `max_budget` y `budget_duration` en `general_settings`, y una
  clave virtual por cliente en lugar de repartir el `master_key`.
- **Backup:** `scripts/backup.sh` hace `pg_dumpall` a `./backups/AAAAMMDD-HHMM.sql.gz` y copia
  `n8n_data`. `restore.sh` hace lo inverso. Ambos idempotentes y probados.
- **Runbook** en `docs/RUNBOOK.md`: arranque, parada, ver logs, cambiar de escenario, añadir un
  modelo, añadir un origen permitido, rotar claves, restaurar backup, y los 5 fallos más probables
  con su diagnóstico (ver sección 9).

**Aceptación.**
- `nmap -p 1-65535 localhost` (o `lsof -nP -iTCP -sTCP:LISTEN`) muestra 8011 público y 5678/4000
  solo en loopback.
- `bash scripts/backup.sh && bash scripts/restore.sh` sobre un stack limpio recupera la cuenta de
  n8n y el historial de chat.
- `docker compose config` no emite warnings.
- El grep de secretos sale vacío.
- `docker stats` en reposo: el stack sin Ollama por debajo de 1.5 GB de RAM.

---

### Fase 10 — Documentación y prueba de humo end-to-end

**Objetivo.** Que cualquier persona (o agente) pueda levantar, verificar y operar el sistema.

**Archivos.** `README.md` (final), `docs/API.md`, `docs/RUNBOOK.md` (completar),
`scripts/smoke-test.sh`.

**Contenido clave.**

- `README.md`: qué es, diagrama, arranque en 5 comandos, tabla de puertos, cómo cambiar de escenario,
  cómo embeber el widget en una web ajena, y enlace a este plan.
- `docs/API.md`: el contrato 5.1 completo con ejemplos de `curl`, códigos de error y límites.
- `scripts/smoke-test.sh` — recorre **todo** el camino y sale con código ≠ 0 al primer fallo:
  1. `/healthz` responde `ok`.
  2. La demo devuelve HTML.
  3. `/widget/chat-widget.js` devuelve JS con `Content-Type` correcto.
  4. LiteLLM lista los tres modelos `chat-*`.
  5. `/api/chat` responde el contrato con un `sessionId` aleatorio.
  6. Segunda llamada con el mismo `sessionId` demuestra memoria.
  7. Preflight CORS: origen permitido 204 con cabecera; origen ajeno sin cabecera.
  8. Rate-limit: ráfaga produce al menos un 429.
  9. Repite 4–6 en el otro `LLM_PROFILE` y **restaura el perfil original al terminar**.
  10. Imprime un resumen con tiempos por paso.

**Aceptación.**
- `bash scripts/smoke-test.sh` pasa en verde desde cero:
  `docker compose down -v && make up && make pull-models && make import-workflows && make smoke`.
- Un lector que solo tenga el `README.md` puede levantar el stack sin preguntar nada.
- `docs/RUNBOOK.md` documenta qué mecanismo de cambio de perfil quedó activo (ver Fase 4).

### Fase 11 — Orquestador intercambiable (plan B ante la licencia de n8n)

> **Estado: ✅ implementada y verificada el 2026-09-08.** Ver "Resultado de la implementación"
> al final de la fase. No sustituye a n8n: lo convierte en una de dos implementaciones
> intercambiables.

**Por qué existe esta fase.** n8n **no es open source**. La imagen que corre este stack lo
declara en su propio `package.json`, comprobado el 2026-09-08:

```bash
$ docker compose exec -T n8n node -e \
    "console.log(require('/usr/local/lib/node_modules/n8n/package.json').license)"
LicenseRef-n8n-sustainable-use
```

La *Sustainable Use License* permite usarlo y modificarlo **para fines internos del negocio**,
pero restringe distribuirlo, revenderlo u ofrecerlo como servicio alojado a terceros; embeberlo
en un producto comercial requiere una licencia comercial de n8n. Para este stack corriendo en el
Mac del equipo **no hay problema**. Lo hay el día que esto se venda a un cliente o se ofrezca
como SaaS. Esta fase compra ese seguro por adelantado, mientras es barato.

**Lo que hace viable el cambio.** El orquestador es la pieza más fácil de sustituir del stack,
porque ya está detrás de un contrato estable (sección 5) y porque el workflow **no usa nodos de
IA**: son 11 nodos core que hacen 6 cosas mecánicas (desviación 5). Traducirlo a ~200 líneas de
código es directo, y el widget, nginx, LiteLLM y el esquema de Postgres no se enteran.

**Objetivo.** Cambiar de orquestador con una variable de entorno, igual que hoy se cambia de
modelo (`LLM_PROFILE`) o de Ollama (`OLLAMA_MODE`).

**Archivos.**

- `services/orchestrator/` — nuevo: `app.py`, `Dockerfile`, `requirements.txt` (o Node; ver abajo)
- `docker-compose.yml` — servicio `orchestrator`, perfiles, `NGX_CHAT_UPSTREAM`
- `services/nginx/templates/default.conf.template` — upstream por variable
- `.env.example` y `.env` — `ORCHESTRATOR=n8n|service`
- `scripts/switch-orchestrator.sh` — nuevo, calcado de `switch-profile.sh`
- `docs/RUNBOOK.md` y `README.md` — cómo se cambia
- `Makefile` — objetivos `switch-n8n` / `switch-service`

**Contenido clave.**

1. **Parametrizar el upstream en nginx.** El destino estaba fijo:

   ```nginx
   set $n8n_upstream  ${NGX_N8N_UPSTREAM};   # http://n8n:5678
   proxy_pass $n8n_upstream/webhook/chat;
   ```

   Pasó a **una sola variable con la ruta incluida**, porque el servicio alternativo no tiene
   `/webhook`:

   ```nginx
   set $chat_upstream ${NGX_CHAT_UPSTREAM};
   proxy_pass $chat_upstream;
   # n8n     -> http://n8n:5678/webhook/chat
   # service -> http://orchestrator:8080/chat
   ```

   Hazlo también en `location = /api/chat/stream`. **Conserva
   `proxy_set_header X-Request-Id $request_id`**: la Fase 12 depende de esa cabecera. Mantén el
   `resolver 127.0.0.11` y el `proxy_pass` con variable — sin eso nginx no arranca si el upstream
   todavía no existe (desviación 4).

2. **El servicio alternativo.** Un solo endpoint `POST /chat` que cumple **exactamente**
   `docs/API.md`. No inventa nada: reproduce lo que hoy hacen los 11 nodos. Traducción literal:

   | Nodo actual | Equivalente en el servicio |
   |---|---|
   | `Validar petición` | `sessionId` y `message` obligatorios y string; `sessionId` ≤ 200 chars; recorta `message` a `CHAT_MAX_MESSAGE_CHARS` (4000) y marca `truncated`; si falla → **400** con el cuerpo de error de `API.md` |
   | `Cargar historial` | `SELECT role, content FROM chat_messages WHERE session_id=$1 ORDER BY created_at DESC LIMIT $2`, con `$2 = max(2, min(50, CHAT_HISTORY_TURNS * 2))` = **20** por defecto (son *turnos*, y cada turno son dos filas), y **darle la vuelta** al resultado: la consulta viene DESC y el modelo los quiere cronológicos |
   | `Construir mensajes` | `[{role:'system', content: CHAT_SYSTEM_PROMPT}, ...historial filtrado a user/assistant, {role:'user', content: message}]`; payload `{model: CHAT_MODEL or 'chat-default', temperature: 0.4, max_tokens: 800, stream: false}` |
   | `Llamar al modelo` | `POST ${LITELLM_BASE_URL}/chat/completions` con `Authorization: Bearer ${LITELLM_MASTER_KEY}` |
   | `Extraer respuesta` | `reply = choices[0].message.content.trim()`; si viene vacío → **502**; devuelve el `model` **de la respuesta del gateway**, no el que se pidió (es lo que delata un fallback: ver el aviso de la sección 0) |
   | `Guardar turno` | `INSERT INTO chat_messages (session_id, role, content, model, meta) VALUES ($1,'user',$2,NULL,$3::jsonb), ($1,'assistant',$4,$5,'{}'::jsonb)` |
   | `Responder 200/400/502` | Los tres cuerpos JSON de `docs/API.md`, sin cambiar una coma |

   **Recomendación de implementación:** Python + FastAPI + `psycopg[binary]` + `httpx`, sobre
   `python:3.13-slim`. Motivo: el resto del stack ya habla Python (los scripts, el healthcheck de
   LiteLLM), son ~200 líneas y la imagen queda por debajo de 150 MB. Node + Express es igual de
   válido si el equipo lo prefiere; lo que **no** es negociable es que cumpla el contrato.

   Debe consumir las mismas variables de entorno que hoy lee el workflow vía `$env`:
   `CHAT_SYSTEM_PROMPT`, `CHAT_HISTORY_TURNS`, `CHAT_MAX_MESSAGE_CHARS`, `CHAT_MODEL`,
   `LITELLM_BASE_URL`, `LITELLM_MASTER_KEY`. Así el comportamiento es idéntico sin duplicar
   configuración.

3. **Selector.** `scripts/switch-orchestrator.sh [n8n|service]`: reescribe `ORCHESTRATOR` en
   `.env`, ajusta `CHAT_UPSTREAM` y recrea `nginx` (levantando o parando el que toque).
   Reutiliza `env_get` de `lib.sh` — **ya corregido**, no reimplementes el parseo (defecto 12).

4. **Perfiles de Compose** para no levantar los dos orquestadores a la vez:
   `profiles: ["orch-n8n"]` en `n8n` y `["orch-service"]` en `orchestrator`.

5. **Ambos comparten la memoria.** Los dos leen y escriben la misma tabla `chat_messages`, así
   que se puede cambiar de orquestador **en mitad de una conversación** sin perder el hilo. Es la
   mejor prueba de que la abstracción es real: hazla.

**Aceptación.**

- `bash scripts/smoke-test.sh` pasa **idéntico** con `ORCHESTRATOR=service`: 17 PASS / 0 FAIL.
  Pega la salida real en el reporte de la fase (regla 3).
- **Paridad:** mismo `sessionId` y mismo mensaje contra los dos orquestadores; los dos devuelven
  el mismo juego de claves y persisten filas con el mismo esquema. Diferencias aceptables: el
  texto del modelo y el recuento de tokens.
- **Continuidad:** empieza una conversación con `n8n`, cambia a `service` a mitad y comprueba que
  sigue recordando los turnos anteriores.
- Con `ORCHESTRATOR=service`, `docker compose stop n8n` **no rompe** `/api/chat`.
- `docker stats` muestra el servicio por debajo de 150 MB en reposo.
- `docker compose --profile orch-service up -d` no levanta n8n.

**Qué NO debe tocar.** El widget, `docs/API.md` (el contrato **no** cambia: si el servicio no
puede cumplirlo, el problema es del servicio), LiteLLM, y el esquema de `chat_messages`.

**Alternativas evaluadas, y por qué no son la primera opción.**

> ⚠️ Las licencias de estos proyectos **cambian**. Estas notas son de 2026-09; verifica la
> licencia vigente antes de adoptar ninguna, igual que se verificó la de n8n arriba.

| Opción | Licencia (verificar) | Veredicto |
|---|---|---|
| **Servicio propio** | La tuya | **Recomendada.** Cero riesgo de licencia, ~200 líneas, arranca en 1 s, se prueba con el smoke que ya existe. Pierdes la edición visual. |
| **Flowise** | Apache 2.0 | La mejor si la edición visual es un requisito duro. Pero es otra plataforma entera que mantener, y su contrato de webhook no es el de la sección 5: necesitarías una capa de traducción igualmente. |
| **Langflow** | MIT | Como Flowise; más orientado a prototipado que a producción. |
| **Node-RED** | Apache 2.0 | Maduro y ligero, pero no es AI-native: acabarías escribiendo los mismos nodos de función que ya tienes. |
| **Windmill / Kestra** | AGPL / Apache | Potentes, pensados para orquestación de datos; sobredimensionados para 6 pasos. |
| **Dify** | Apache 2.0 *modificada* | Añade restricciones (multi-tenant, marca). Reabre exactamente el problema que esta fase quiere cerrar. |

**Decisión abierta:** si la edición visual por parte de gente no técnica resulta ser un requisito
real y no un lujo, la respuesta es Flowise y esta fase cambia de forma. Pregúntalo **antes** de
escribir código.

**Resultado de la implementación (2026-09-08).**

Implementada como estaba previsto: **servicio propio en FastAPI**, no Flowise. La edición
visual por gente no técnica no ha aparecido nunca como requisito en este proyecto y la razón de
la fase era la licencia, así que se tomó la opción recomendada.

| Criterio | Resultado |
|---|---|
| `smoke-test.sh` con `ORCHESTRATOR=service` | ✅ **17 PASS / 1 WARN / 0 FAIL**, idéntico a n8n (la WARN es el perfil cloud sin API key) |
| Paridad de contrato | ✅ `scripts/parity-test.sh` — 6 PASS / 0 FAIL |
| Continuidad a mitad de conversación | ✅ conversación abierta en n8n y continuada por el servicio recordando el turno anterior |
| `docker stop n8n` no rompe `/api/chat` | ✅ n8n quedó `exited` durante toda la batería |
| Memoria del servicio | ✅ **41,75 MiB** (límite del criterio: 150 MB) |
| El perfil no levanta n8n | ✅ `COMPOSE_PROFILES=orch-service` |

Novedades respecto a lo planeado:

- **`scripts/parity-test.sh`**, no previsto: convierte el criterio de aceptación en un comando
  repetible (`make parity`) en vez de una comprobación de una sola vez. Manda lo mismo a los dos
  orquestadores sobre la **misma** `sessionId`, compara claves y tipos del JSON, verifica la
  continuidad y los errores, y restaura el orquestador original con un `trap EXIT`.
- **El cambio de perfil se hace con `COMPOSE_PROFILES` en el `.env`**, no con `--profile` en cada
  llamada. Compose lo lee del fichero, así que `make up`, `bootstrap.sh` y el resto de scripts
  siguen funcionando sin tocarlos.
- **Se quitó `depends_on: n8n` de `nginx`.** Con perfiles, esa dependencia apuntaría a un
  servicio no activo y Compose fallaría. Era innecesaria: nginx arranca sin el upstream gracias
  al `resolver` (desviación 4).
- **El contenedor que se desactiva se para, no se borra.** Su volumen (workflows, credenciales)
  sobrevive y vuelve intacto al cambiar de vuelta.
- **`env_set` añadido a `scripts/lib.sh`**, para reescribir variables del `.env` sin repetir el
  `sed` portable BSD/GNU en cada script.
- **Corregido un dato falso del propio plan:** la tabla de traducción decía que el historial se
  limita a `CHAT_HISTORY_TURNS`; en realidad es `max(2, min(50, TURNS * 2))` = 20, porque son
  *turnos* y cada turno son dos filas. Ya está corregido arriba.

**Lo que sigue sin cubrir:** el servicio propio **no implementa SSE**. `CHAT_STREAM_UPSTREAM`
apunta a su endpoint síncrono, y el widget cae al modo no-streaming solo, que es exactamente lo
que ya hacía con n8n (Fase 8 nunca se activó). Si algún día se activa el streaming, hay que
hacerlo en los dos orquestadores.

---

### Fase 12 — Observabilidad: ver las conversaciones y los errores

> **Estado: ✅ implementada y verificada el 2026-09-08**, después de la Fase 11 y por tanto
> instrumentando **los dos** orquestadores. Ver "Resultado de la implementación" al final.

**Punto de partida, medido y no supuesto (2026-09-08).** Hay bastante más de lo que parece. El
problema no es que falten datos: es que están en tres sitios y **sin correlacionar**.

| Capa | Qué hay **ya** | Dónde se ve hoy | Comprobado |
|---|---|---|---|
| Edge (nginx) | log JSON por petición: `id`, `status`, `rt`, `ut`, `origin`, `ua` | `docker compose logs nginx` | ✅ emite JSON válido |
| Gateway (LiteLLM) | `LiteLLM_SpendLogs`: modelo real, tokens, coste, latencia, `cache_hit` | **UI en `http://127.0.0.1:4000/ui`** | ✅ `/ui` → 200; 43 filas tras el smoke |
| Conversación | `chat_messages` + vista `chat_sessions` | `psql` | ✅ |
| Errores | tabla `LiteLLM_ErrorLogs` | — | ⚠️ existe, 0 filas |

**La UI de LiteLLM ya está levantada y nadie la ha abierto.** Antes de añadir nada, éntrala:
puede que cubra la mitad de lo que hace falta.

Lo que falta de verdad:

1. **Correlación.** El `request_id` que nginx genera y **ya reenvía** como `X-Request-Id` no
   llega ni a `chat_messages` ni a `SpendLogs`. Hoy no se puede seguir una petición entre capas.
2. **Errores del chat.** `chat_messages` solo guarda turnos con éxito. Un 502 no deja rastro de
   **por qué** falló.
3. **Un solo sitio donde mirar.** Hoy son tres, más `docker logs`.
4. **Retención.** `json-file` 10 MB × 3 por servicio y sin búsqueda: un fin de semana de tráfico
   se come el histórico.

**Objetivo.** Que dado un `request_id` se pueda reconstruir la conversación completa con su
latencia, su coste y su error si lo hubo — **sin** meter un stack de observabilidad pesado ni
licencias que reabran el problema de la Fase 11.

**12.1 Correlación — primero esto, y no añade ningún servicio.**

- El orquestador lee `X-Request-Id` (nginx ya la manda) y la guarda en
  `chat_messages.meta->>'request_id'`. La columna `meta` ya es `JSONB` y hoy se guarda vacía: no
  hace falta migración de esquema.
- El orquestador pasa la sesión al gateway para que LiteLLM la grabe: `"user": "<sessionId>"` en
  el cuerpo y `"metadata": {"session_id": ..., "request_id": ...}`. `SpendLogs` ya tiene las
  columnas `end_user`, `session_id`, `metadata` y `request_tags` esperando.
  **Verifica cuáles rellena tu versión** antes de darlo por bueno.
- Índice: `CREATE INDEX ON chat_messages ((meta->>'request_id'));`
- Vista `chat_trace` que una `chat_messages` con `LiteLLM_SpendLogs`. Ojo: **están en bases
  distintas** (`chatbot` y `litellm`). Opciones: `postgres_fdw`, o —más simple— que la consola de
  12.3 abra dos conexiones. Decide y anótalo aquí.

> **Decisión de privacidad.** LiteLLM puede guardar el texto íntegro de prompts y respuestas en
> `SpendLogs` (`general_settings: store_prompts_in_spend_logs: true` — **verifica el nombre
> exacto** en la versión instalada). Es cómodo para depurar y es una copia más de las
> conversaciones de tus usuarios, en otra base. `chat_messages` ya guarda ese texto: probablemente
> **no lo necesites**. Actívalo solo si sabes por qué.

**12.2 Errores.**

- Tabla nueva `chat_errors` en la base `chatbot`, escrita por el orquestador en el camino de
  fallo (los nodos "Responder 400"/"Responder 502", o el `except` del servicio):

  ```sql
  CREATE TABLE IF NOT EXISTS chat_errors (
    id          BIGSERIAL PRIMARY KEY,
    request_id  TEXT,
    session_id  TEXT,
    stage       TEXT NOT NULL,          -- validate | history | model | persist
    http_status INT  NOT NULL,
    error       TEXT NOT NULL,
    payload     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
  );
  CREATE INDEX IF NOT EXISTS chat_errors_created_idx ON chat_errors (created_at DESC);
  ```

  Va en `services/postgres/initdb/01-databases.sh` **y** en un script de migración aparte para
  los volúmenes que ya existen: `initdb` solo corre con el volumen vacío, que fue exactamente la
  trampa del defecto 11.
- **Dozzle** (MIT, ~10 MB) como visor de logs en el navegador: un servicio, sin configuración, ve
  los 6 contenedores en tiempo real con filtro y búsqueda. Es la mejor relación esfuerzo/valor de
  toda esta fase.
  - Monta el socket **en solo lectura** (`/var/run/docker.sock:/var/run/docker.sock:ro`) y
    **publícalo solo en loopback** (`127.0.0.1:9999:8080`). Un visor de logs con acceso al socket
    de Docker es una llave maestra del host: no lo expongas como el 8011.

**12.3 Consola de conversaciones.**

- Vistas SQL de conveniencia y objetivos de Makefile — el 80 % del valor por el 5 % del esfuerzo:
  - `make chats` — últimas 20 sesiones: `session_id`, nº de mensajes, inicio, último, modelo
  - `make chat SID=xxx` — la conversación completa de una sesión
  - `make errors` — últimos 20 errores con su `stage` y su `request_id`
- **Opcional**, solo si se pide: página `/admin` de solo lectura servida por nginx, protegida con
  `auth_basic` y restringida a loopback. Si se hace, **no** reutilices el `location /api/chat` ni
  le des ninguna capacidad de escritura.

**12.4 Opcional, y explícitamente no recomendado de entrada: Langfuse.**

Langfuse (núcleo MIT) es la herramienta correcta si algún día se quiere trazabilidad seria de
LLM: traces, prompts versionados, evaluaciones, feedback del usuario. Y encaja bien aquí por una
razón arquitectónica: LiteLLM tiene *callback* nativo (`litellm_settings: success_callback:
["langfuse"]` y `failure_callback`), así que **instrumentas en el gateway y la observabilidad
sobrevive al cambio de orquestador de la Fase 11** — n8n o servicio propio, da igual, todo pasa
por LiteLLM.

El pero es el peso: **Langfuse v3 autoalojado no es un contenedor, son varios** (web, worker,
ClickHouse, Redis y almacenamiento tipo S3/MinIO). Para un stack que hoy entero cabe en 1.5 GB,
eso es multiplicar el tamaño por una trazabilidad que quizá aún no necesitas.

**Recomendación:** haz 12.1–12.3 primero. Si al cabo de unas semanas te descubres queriendo
comparar prompts o medir calidad, entonces Langfuse. Verifica antes los requisitos de la versión
del momento; si vuelve a existir un modo "solo Postgres", cambia el veredicto.

**Aceptación.**

- Dado un `request_id` sacado del log de nginx, **una sola consulta** devuelve la conversación,
  el modelo real, los tokens, la latencia y el error si lo hubo.
- Forzar un fallo real (`docker compose stop litellm` y mandar un chat) deja **una fila en
  `chat_errors`** con `stage='model'`, y `/api/chat` devuelve 502 con el cuerpo de `API.md`.
- `make chats`, `make chat SID=...` y `make errors` funcionan sobre una conversación recién creada.
- Dozzle en `http://localhost:9999` lista los 6 contenedores y filtra por texto.
- `lsof -nP -iTCP -sTCP:LISTEN` sigue mostrando **solo el 8011** fuera de loopback.
- `docker stats`: lo añadido por debajo de 50 MB.
- `bash scripts/smoke-test.sh` sigue en verde: la instrumentación no puede romper el camino feliz.
- Si la Fase 11 ya está hecha, la correlación funciona **con los dos orquestadores**.

**Qué NO debe tocar.** El contrato de la sección 5, el rate-limit y el CORS del edge, y la regla
de que solo el 8011 es público.

**Descartadas, y por qué.**

| Opción | Licencia | Por qué no |
|---|---|---|
| **Grafana + Loki** | AGPLv3 | La copyleft de red reabre justo la conversación de licencias de la Fase 11, y son 2–3 contenedores más para un stack de un solo usuario. Reconsiderar si esto crece a varios nodos. |
| **Metabase** | AGPLv3 | Mismo problema de licencia, más JVM. Para cuatro consultas SQL, `make chats` sobra. |
| **ELK / OpenSearch** | Elastic / Apache | Desproporcionado: más RAM que todo el stack junto. |
| **Prometheus + Grafana** | Apache / AGPL | Da métricas, no conversaciones. Útil el día que haya SLOs; hoy no responde a "¿qué le contestó el bot a este usuario?". |

**Resultado de la implementación (2026-09-08).**

| Criterio | Resultado |
|---|---|
| Un `request_id` de nginx reconstruye el turno en **una consulta** | ✅ `make trace RID=…` devuelve mensaje, respuesta, modelo, tokens, latencia y error |
| Fallo real deja fila en `chat_errors` | ✅ con `litellm` parado: 502 con el cuerpo de `API.md` y fila `stage='model'`, en **los dos** orquestadores |
| `make chats` / `chat` / `errors` | ✅ |
| Dozzle lista los contenedores | ✅ `http://localhost:9999` |
| Solo el 8011 fuera de loopback | ✅ `lsof`: `*:8011`; 4000, 5678 y 9999 en `127.0.0.1` |
| Memoria añadida | ✅ Dozzle por debajo de 20 MB |
| El smoke sigue verde | ✅ 17 PASS / 0 FAIL |

**Decisión de diseño que cambió respecto al plan: no se usa `postgres_fdw`.**

El plan proponía cruzar `chat_messages` con `LiteLLM_SpendLogs`, que viven en bases distintas.
Se descartó por tres razones: `CREATE EXTENSION` exige superusuario, `IMPORT FOREIGN SCHEMA` no
puede correr en `initdb` porque las tablas de LiteLLM **todavía no existen** en ese momento
(las crea LiteLLM al arrancar, después de Postgres), y el resultado sería una dependencia frágil
entre dos servicios.

En su lugar, **el orquestador guarda las métricas que ya recibe** del gateway (`usage`,
`finish_reason`, y la latencia que él mismo mide) en `chat_messages.meta` de la fila del
asistente. La columna ya era `JSONB` y estaba vacía: cero migraciones. La vista `chat_trace`
resuelve la consulta entera dentro de la base `chatbot`. `LiteLLM_SpendLogs` sigue siendo la
fuente de verdad de coste y `cache_hit`, consultable en su propia UI.

**Sobre `store_prompts_in_spend_logs`: no se activó.** Habría dejado una segunda copia del texto
de las conversaciones en la base de LiteLLM sin aportar nada — `chat_messages` ya lo guarda. La
decisión de privacidad que planteaba el plan se resuelve, por tanto, en "no".

Otras novedades:

- **`services/postgres/schema.sql`**, no previsto: el DDL estaba escrito a mano dentro de
  `initdb`, que **solo corre con el volumen vacío**. Ahora vive en un único fichero idempotente
  que aplican tanto `initdb` como `scripts/migrate.sh` (`make migrate`), y `bootstrap.sh` lo
  invoca en cada arranque. Es la lección del defecto 11 convertida en mecanismo.
- **`scripts/console.sh`** concentra las cuatro consultas; el `Makefile` solo delega.
- **La correlación ya estaba a medias y nadie lo sabía:** el workflow original ya guardaba
  `meta.requestId` en la fila del usuario, y ya mandaba `user: sessionId` al gateway (por eso
  `SpendLogs.end_user` venía relleno). Faltaba extenderlo a la fila del asistente y añadir las
  métricas.
- **Bug encontrado y corregido durante la implementación:** al insertar el nodo
  "Registrar error 400" delante de "Responder 400", `$json` pasó a ser la salida del `INSERT` y
  **el 400 empezó a devolver el cuerpo vacío**. El nodo de respuesta ahora referencia
  `$('Validar petición')` explícitamente. Lo detectó `parity-test.sh`, que compara el
  `error.code` y no solo el código HTTP — justificando por sí solo el haberlo escrito.

---

### Fases 13–16 · La agencia de coches (bloque)

> **Estado: propuesto, pendiente de ajuste.** Escrito el 2026-09-09 a partir de un caso real:
> una agencia Volkswagen que quiere responder por inventario, agendar citas y consultar sus
> políticas. Las cuatro fases se diseñan juntas pero se ejecutan y se prueban por separado.

**El objetivo declarado no es entregar funcionalidad, es medir acoplamiento.** Los tres
dominios van en contenedores independientes a propósito, para poder pararlos de uno en uno y
ver **hasta dónde aguanta el chatbot** sin ellos. Cualquier atajo que comparta base de datos
entre dominios destruye justamente lo que se quiere medir.

#### Decisiones de partida (verificadas en la máquina el 2026-09-09)

| Hecho | Consecuencia |
|---|---|
| `chat-default` (qwen2.5:7b) **sí** hace *tool calling* | El agente puede correr en local |
| `chat-fast` (gemma3:4b) **rechaza** *tools* con error duro | Queda excluido de toda ruta con herramientas |
| El `enum` del esquema normaliza "Toureg"→`Touareg`, "tigan"→`Tiguan` | La desambiguación es gratis: va en el esquema, no en código |
| `nomic-embed-text` está instalado (768 dims) y **nadie lo usa** | El RAG no necesita descargar nada |
| LiteLLM **no** tiene alias de embeddings | Hay que añadir `embed-default` (Fase 16) |
| `postgres:17-alpine` **no** trae pgvector | La base de la agencia usa `pgvector/pgvector:pg17` |

> ⚠️ **Mina en la configuración actual.** `config.local.yaml` define
> `fallbacks: chat-default: ["local-small"]`, y `local-small` es gemma3:4b. La primera vez que
> falle una petición con herramientas, el fallback **no rescata nada**: devuelve un 400 duro.
> Hay que corregirlo en la Fase 13 antes de tocar nada más.

#### Topología

Cuatro contenedores nuevos, todos bajo el perfil `agencia` para que no pesen en el stack base:

```
                        orquestador  (bucle de herramientas — Fase 13)
                              │  HTTP, nunca SQL directo
              ┌───────────────┼───────────────┐
              ▼               ▼               ▼
        inventory:8090  appointments:8091  policies:8092
              └───────────────┼───────────────┘
                              ▼
                    agencia-db  (pgvector/pgvector:pg17)
                 bases: inventario · citas · politicas
                 un rol por servicio, sin permisos cruzados
```

**El orquestador habla HTTP con los tres, nunca SQL.** Es la regla que hace medible el
acoplamiento: si un servicio se cae, se cae su tool y nada más.

> **Decisión abierta D1 · una base o tres.** Aquí se propone **un** contenedor Postgres con
> tres bases y tres roles sin permisos cruzados. Aísla lo que importa (ningún servicio puede
> leer los datos de otro) y cuesta ~40 MB en vez de ~120. La alternativa —un Postgres por
> servicio— es más purista y hace la prueba de fallo más contundente (parar la base de citas
> sin tocar la de inventario). Cambiar de una a otra es cambiar tres cadenas de conexión.

---

### Fase 13 — Bucle de herramientas en el orquestador

**Objetivo.** Que el orquestador deje de ser una tubería lineal y pase a ser un bucle acotado
capaz de llamar herramientas. Es el habilitador de las tres fases siguientes y **no añade
ningún contenedor**.

**Archivos.** `services/orchestrator/app.py`, `services/orchestrator/tools/` (nuevo),
`services/litellm/config.local.yaml` y `config.cloud.yaml` (fallbacks),
`services/postgres/schema.sql` (tabla `tool_calls`), `.env`.

**Contenido clave.**

- **El bucle.** Llamar al modelo → si la respuesta trae `tool_calls`, ejecutarlas, añadir los
  resultados como mensajes `role:"tool"` y volver a llamar. **Máximo 3 vueltas**, timeout de
  10 s por herramienta. Al agotar las vueltas se responde con lo que haya, nunca se cuelga.
- **Registro de herramientas** en `tools/`: cada una declara su esquema JSON y su handler. El
  handler es **siempre** una llamada HTTP a un servicio de dominio. Ningún handler abre una
  conexión a la base de otro dominio: esa es la regla que se está poniendo a prueba.
- **`TOOLS_ENABLED`** en `.env` (lista separada por comas). Permite apagar dominios y observar
  la degradación sin desmontar nada. Es el instrumento de medida de esta fase.
- **Degradación, no caída.** Si un servicio de dominio no responde, la herramienta devuelve un
  error estructurado y el modelo dice "ahora mismo no puedo consultar el inventario". **No** se
  convierte en un 502 para el usuario.
- **Taxonomía en el prompt.** Los seis modelos y las tres versiones van en el *system prompt*,
  para que el modelo no invente un "Polo Sportline". Los datos que cambian (unidades, precios)
  **nunca** van en el prompt: salen de las herramientas.
- **Tabla `tool_calls`** (`request_id`, `iteracion`, `herramienta`, `argumentos`, `estado`,
  `latencia_ms`, `error`). El día que alguien pregunte "¿por qué dijo que teníamos un Touareg?",
  esta tabla es la única respuesta posible.
- **Corregir el fallback** de `chat-default` para que no apunte a un modelo sin soporte de
  herramientas.

**Aceptación.**

- Con los tres servicios de dominio **parados**, el chat sigue conversando con normalidad y
  `make test` sigue en verde. La degradación es el criterio principal de esta fase.
- Una pregunta de inventario produce **exactamente una** llamada a herramienta, visible en
  `tool_calls`.
- Una herramienta que siempre pide otra vuelta se corta a las 3 iteraciones (test dedicado).
- Una herramienta que tarda 30 s se corta a los 10 y el usuario recibe respuesta.
- `make parity` sigue pasando: n8n no tiene herramientas, y eso es aceptable y documentado
  —a partir de aquí los dos orquestadores **dejan de ser equivalentes** y hay que decirlo.

**Qué NO tocar.** El contrato de `/api/chat` (aún no), el widget, el edge.

---

### Fase 14 — Servicio de inventario

**Objetivo.** Responder con la verdad sobre unidades disponibles, con el dato saliendo siempre
de una base y nunca del modelo.

**Archivos.** `services/inventory/` (`app.py`, `Dockerfile`, `requirements.txt`, `schema.sql`,
`seed.sql`), `docker-compose.yml`, tools del orquestador.

**Contenido clave.**

- **Esquema**, siguiendo la corrección del enunciado (*unidades disponibles*, no unidades
  físicas individuales):

  ```sql
  modelos     (id, nombre)              -- Polo, Jetta, Tera, Taos, Tiguan, Touareg
  versiones   (id, modelo_id, nombre)   -- Trendline, Comfortline, Highline
  existencias (version_id PK, unidades, precio_desde, actualizado_at)
  ```

  > **Límite consciente de este modelo:** con un contador no se puede responder "¿de qué
  > colores lo tienen?" ni "¿qué año es?". Si eso hace falta, hay que pasar a una fila por
  > unidad física (VIN, color, año) y el contador se vuelve un `COUNT(*)`. La migración es
  > aditiva; empezar por el contador no cierra esa puerta.

- **Datos de prueba** en `seed.sql`, explícitamente ficticios y fáciles de editar. Arrancan con
  lo indicado: Polo → Trendline 5, Comfortline 2, Highline 7. El resto de modelos se rellenan
  con cifras coherentes y **marcadas como inventadas** en un comentario del propio fichero.
- **API:** `GET /health`, `GET /vehiculos?modelo=&version=`, `GET /catalogo` (la taxonomía, que
  el orquestador usa para construir el prompt sin duplicarla a mano).
- **Herramienta** `buscar_vehiculos(modelo?, version?)`, con `enum` en los dos campos. La
  normalización de "Toureg" ya está verificada.
- **Búsqueda tolerante en SQL de todos modos:** `unaccent` + `ILIKE`. El `enum` cubre al modelo,
  pero la API también la puede llamar otra cosa.

**Aceptación.**

- "¿Tienen el Polo Highline?" responde **7 unidades**, y cambiar la fila en la base cambia la
  respuesta sin reiniciar nada. Es la prueba de que el dato no está en el prompt.
- "¿Tienen Toureg?" resuelve a Touareg.
- "¿Cuántos Tiguan quedan en total?" suma las tres versiones correctamente.
- Con el servicio **parado**, el chat lo dice con naturalidad y responde 200, no 502.
- Preguntar por un modelo que no existe ("¿tienen Golf?") → dice que no, **no lo inventa**.

**Qué NO tocar.** La base `chatbot`. El inventario vive en su propia base.

---

### Fase 15 — Servicio de citas y widget de agenda

**Objetivo.** Agendar, reagendar y cancelar sin que dos personas puedan quedarse con el mismo
hueco, y sin obligar al modelo a interpretar fechas en texto libre.

**Archivos.** `services/appointments/`, `docker-compose.yml`, tools del orquestador,
**`services/widget/src/chat-widget.js`**, `docs/API.md`.

**Contenido clave.**

- **El horario es configuración, y los huecos se calculan.** Guardar cada slot del próximo año
  es una pesadilla de mantenimiento:

  ```sql
  horario_config (dia_semana, apertura, cierre, duracion_min, asesores)
  excepciones    (fecha, cerrado, apertura, cierre, motivo)   -- festivos, días especiales
  citas          (id, codigo, nombre, telefono, inicio, fin, asesor,
                  modelo, version, estado, creada_at)
  ```

- **El doble-booking lo impide la base, no el código.** Con dos personas escribiendo a la vez,
  comprobar en la aplicación tiene una ventana de carrera. Postgres lo cierra de raíz:

  ```sql
  CREATE EXTENSION IF NOT EXISTS btree_gist;
  ALTER TABLE citas ADD CONSTRAINT sin_solape
    EXCLUDE USING gist (asesor WITH =, tstzrange(inicio, fin) WITH &&)
    WHERE (estado = 'activa');
  ```

- **Idempotencia.** `POST /citas` acepta `Idempotency-Key`. El modelo puede reintentar; la
  persona no puede acabar con dos citas.
- **Confirmación en dos pasos.** El modelo **propone**, la persona **confirma**, y solo entonces
  se escribe. Un 7B se equivoca interpretando "el jueves" más de lo aceptable.
- **Identidad para cancelar y reagendar.** Un `codigo_cita` corto que se le entrega al usuario;
  las herramientas de modificación lo exigen y además acotan por `sessionId`.
  > Esto conecta con el hallazgo **S12** de `SECURITY.md`: no hay autenticación de usuario
  > final, y una cita contiene datos personales. El código no es autenticación de verdad, pero
  > cierra el agujero obvio de cancelar la cita de otro. **Si esto sale a producción, hace falta
  > algo más.**
- **El widget dentro del chat.** El contrato gana un campo **opcional**:

  ```json
  { "sessionId": "...", "reply": "Estos huecos tengo el jueves:", "model": "...",
    "ui": { "type": "slots",
            "opciones": [ {"id":"s1","label":"jue 11, 10:00","valor":"2026-09-11T10:00"} ] } }
  ```

  Dos tipos para empezar: `slots` (elegir hora) y `confirmar` (sí/no). El widget los pinta como
  botones y al pulsar manda el `valor` como siguiente mensaje.

  > **Es un cambio del contrato estable (regla 7):** hay que actualizar `docs/API.md`, el widget
  > y este plan **en el mismo commit**. El campo es **aditivo y opcional** a propósito: un
  > cliente que lo ignore sigue funcionando, porque el `reply` en texto siempre describe las
  > mismas opciones. Eso mantiene compatibles los embeds que ya existan.

- **API:** `GET /disponibilidad?desde=&hasta=`, `POST /citas`, `PATCH /citas/{codigo}`,
  `DELETE /citas/{codigo}`.
- **Herramientas:** `consultar_disponibilidad`, `crear_cita`, `reagendar_cita`, `cancelar_cita`.

**Aceptación.**

- **Prueba de concurrencia real:** dos peticiones simultáneas al mismo hueco → una crea y la
  otra recibe conflicto. Sin esta prueba, la restricción de exclusión no está verificada.
- Cancelar sin `codigo_cita` → rechazado. Cancelar con el código de otra sesión → rechazado.
- Reagendar libera el hueco anterior en la misma transacción.
- Un día marcado como excepción no ofrece huecos.
- El widget pinta los huecos y al pulsar uno queda agendado.
- **Un cliente que ignora `ui` sigue pudiendo agendar** escribiendo la hora.
- `Idempotency-Key` repetida no crea una segunda cita.

---

### Fase 16 — Servicio de políticas (RAG)

**Objetivo.** Responder sobre financiamiento, garantía y políticas **citando la fuente**, y
decir "no lo sé" cuando no está en los documentos.

**Archivos.** `services/policies/`, `docs/politicas/*.md` (el corpus),
`services/litellm/config.*.yaml` (alias de embeddings), `docker-compose.yml`, `Makefile`.

**Contenido clave.**

- **Aquí sí toca RAG**, y solo aquí: las políticas son prosa de verdad, no una tabla. El
  inventario no lo es (Fase 14) y por eso no lo usa.
- **Alias de embeddings en LiteLLM**, que hoy no existe:

  ```yaml
  - model_name: embed-default
    litellm_params:
      model: ollama/nomic-embed-text
      api_base: os.environ/OLLAMA_BASE_URL
  ```

  Así el servicio de políticas **no habla con Ollama directamente**: pasa por el gateway como
  todo lo demás, y cambiar a embeddings de nube es editar el YAML (regla 6 del plan).
- **Almacenamiento:** pgvector, columna `vector(768)` — la dimensión ya está verificada.
- **Troceado por encabezado, no por tamaño ciego.** Una política tiene estructura ("Garantía →
  Exclusiones"); partirla cada 500 caracteres separa la excepción de la regla que modifica, y
  eso produce respuestas peligrosamente incompletas.
- **Ingesta idempotente:** `make ingest-politicas`. Reingesta = mismo resultado.
- **API:** `GET /health`, `POST /buscar {pregunta, k}` → fragmentos con documento, sección y
  puntuación.
- **Herramienta** `consultar_politica(pregunta)`.
- **Umbral de similitud.** Por debajo del umbral la herramienta devuelve **vacío**, y el prompt
  obliga a responder "no tengo esa información". Sin umbral, el vecino más cercano siempre
  existe y el modelo redacta una política inventada con total aplomo.
- **Citas obligatorias.** La herramienta devuelve la fuente y el prompt exige mencionarla.
  Hablando de garantías y financiamiento, una respuesta sin fuente es una responsabilidad legal.

**Aceptación.**

- Una pregunta cubierta por los documentos se responde **citando** documento y sección.
- Una pregunta **no** cubierta ("¿tienen seguro de vida?") → dice que no lo sabe. Es el criterio
  más importante de la fase.
- Reingestar dos veces no duplica fragmentos.
- Con el servicio parado, el resto del chat sigue funcionando.
- Una política editada y reingestada cambia la respuesta.

**Qué NO tocar.** El inventario. La tentación de meter el catálogo en el índice vectorial está
descartada con evidencia: ver las decisiones de partida de este bloque.

---

### Lo que este bloque debe enseñarnos

Como el objetivo declarado es medir, conviene decidir de antemano qué se mira al terminar:

1. **¿Aguanta la degradación?** Con los tres dominios caídos, ¿el chat sigue siendo útil o se
   vuelve inservible?
2. **¿Cuántas herramientas soporta qwen2.5:7b antes de equivocarse?** Se empieza con 7. El
   punto de ruptura es el dato más valioso de todo el bloque.
3. **¿Hace falta la nube?** Si el modelo local falla al encadenar dos herramientas (buscar coche
   *y luego* agendar), la respuesta es `chat-smart`, y el interruptor 2 ya existe.
4. **¿Cuánto cuesta cada dominio?** Latencia añadida por llamada a herramienta, medida en
   `tool_calls`.

Estas cuatro respuestas se anotan aquí al cerrar el bloque.

---

### Resultado del bloque de la agencia (implementado el 2026-09-09)

Las cuatro fases están implementadas y verificadas. **77 pruebas en verde**
(`make test`), de las cuales 25 son del bloque. Lo interesante no es que funcione:
es el mapa de dónde se rompe.

#### Ajustes sobre lo planeado

| Decisión | Cómo quedó |
|---|---|
| D1 · una base o tres | **Una**: `agencia-db` (pgvector/pgvector:pg17) con tres bases y tres roles sin permisos cruzados |
| D2 · contador o unidades físicas | **Unidades físicas.** 97 filas con VIN, color, año, precio, estado y ubicación. Permite responder por color y año, imposible con un contador |
| D3 · campo `ui` | Implementado, **opcional y aditivo**. El widget pinta los huecos como botones; un cliente que lo ignore sigue funcionando |
| gemma3:4b | **Eliminado.** No soporta herramientas. Sustituido por `qwen2.5:3b-instruct` en `chat-fast` y borrado del disco (3,3 GB) |
| n8n | **Degradado, no borrado.** El orquestador por defecto pasa a ser el servicio propio; n8n queda tras su perfil como camino heredado, sin herramientas |

#### Los cuatro fallos que aparecieron al ejecutar

Ninguno se vio al diseñar. Todos se arreglaron.

17. **El modelo no sabe en qué día vive.** Al agendar "el jueves", qwen2.5:7b envió
    `2023-09-10` — el año de sus datos de entrenamiento. El servicio lo rechazó por
    estar en el pasado, así que la defensa del servidor funcionó, pero ninguna cita
    se podía crear. **Arreglo:** la fecha y hora actuales se inyectan en el *system
    prompt* en cada petición.

18. **El modelo se inventó un código de cita completo.** Dijo *"Tu código es
    ARZ12345, guárdalo"* sin haber llamado nunca a `crear_cita`. Alguien se habría
    presentado en la agencia con una cita inexistente. **Arreglo:** una guarda en el
    orquestador (`desmentir_si_inventa`) que detecta afirmaciones transaccionales sin
    la herramienta que las respalda y sustituye la respuesta. El prompt ayuda pero
    **no basta**: es una salvaguarda de servidor, no de instrucción.

19. **Ocho herramientas son demasiadas para un 7B.** Con 8, el modelo empezó a
    escribir la llamada como *texto* (`-cancelar_cita {"codigo": …}`) en vez de
    emitirla. **Arreglo:** `consultar_cita`, `reagendar_cita` y `cancelar_cita`
    fusionadas en `gestionar_cita(codigo, accion)`. De 8 a 6, y volvió a funcionar.
    Es la confirmación de lo que ya se sospechaba: **menos herramientas y más romas**.

20. **`nomic-embed-text` exige prefijos de tarea.** Sin `search_document:` al indexar
    y `search_query:` al preguntar, el espacio vectorial no queda separado y la
    similitud es inservible como filtro. **Arreglo:** prefijos aplicados y reingesta
    forzada cambiando el hash.

21. **El modelo mandó `"null"` como cadena y dejó la búsqueda en cero.** Encontrado en
    uso real, no en las pruebas. Tras responder correctamente *"tenemos 4 unidades de
    Tiguan Highline"*, el usuario dijo "sí" y el bot contestó *"no tenemos unidades
    disponibles"*. En `tool_calls` estaban las dos llamadas seguidas:

    ```
    {"modelo": "Tiguan", "version": "Highline"}                   -> 4 unidades
    {"color": "null", "modelo": "Tiguan", "version": "Highline"}  -> 0 unidades
    ```

    El modelo rellenó el parámetro opcional con la **cadena** `"null"` en vez de
    omitirlo, y el servicio buscó `color LIKE '%null%'`.

    **Arreglo en dos capas:** `limpiar_argumentos()` descarta los centinelas
    textuales (`null`, `none`, `undefined`, `n/a`, `-`, …) en el despacho de
    herramientas —vale para todas, incluidas las futuras— y el servicio de inventario
    los descarta también por su cuenta, porque su API no puede fiarse de quien la
    llame.

    **Y una mejora que el fallo hizo evidente:** cuando un filtro deja la búsqueda a
    cero *pero sin él sí hay stock*, el servicio ahora lo dice explícitamente
    (`hay_sin_filtro`). "No hay en rojo" y "no tenemos ese coche" son cosas muy
    distintas, y el modelo las confundía. Ahora responde *"no lo tenemos en rojo, pero
    hay 4 en Gris Platino y Negro Profundo"*.

    Lección general, la tercera de este tipo: **no se puede confiar en los argumentos
    que rellena el modelo.** Ni en que respete el `enum` (defecto de los alias), ni en
    que sepa la fecha (defecto 17), ni en que omita lo que no aplica.

Además, dos fallos propios de la construcción: el `CHECK (asesores BETWEEN 1 AND 20)`
impedía registrar un día cerrado (0 asesores), y `scripts/agencia-seed.sh` **se tragaba
los errores en silencio** — el segundo hizo invisible al primero durante un rato.

#### Las cuatro preguntas que el bloque tenía que responder

**1 · ¿Aguanta la degradación?** **Sí, y es el mejor resultado del bloque.** Con los
tres dominios parados, el chat conversa con normalidad y ante una pregunta de
inventario responde *"ahora mismo no puedo verificar la disponibilidad"* con **HTTP
200**, no un 502. Se apagan con `TOOLS_ENABLED` o parando el contenedor; el efecto es
el mismo.

**2 · ¿Cuántas herramientas aguanta qwen2.5:7b?** **Seis sí, ocho no.** A las ocho
empieza a narrar las llamadas en vez de emitirlas. Y hay un segundo límite más sutil:
con una intención mixta ("quiero agendar una cita **para ver el Tiguan**") el modelo
duda entre el dominio de citas y el de inventario, y a veces narra en vez de llamar.
Con la intención aislada ("¿qué horarios tienen libres?") acierta siempre.

**3 · ¿Hace falta la nube?** **Para lo transaccional, sí lo recomiendo.** El flujo de
cita completo funciona en local —verificado: código `TDB27K` en la respuesta y la
misma fila en la base—, pero necesitó tres intentos de afinado y sigue siendo sensible
al fraseo. Para consultar inventario y políticas, el modelo local va sobrado.

**4 · ¿Cuánto cuesta cada dominio?** Las herramientas responden entre 20 y 60 ms; el
coste real es la vuelta extra al modelo, que **duplica la latencia** de la respuesta.
Medible en `tool_calls` y en la vista `tool_usage`.

#### Límite conocido y no resuelto: el umbral del RAG

Un umbral de similitud **no es un detector fiable de "no lo sé"**. Medido, con los
prefijos ya aplicados:

| Pregunta | Score | ¿Está en las políticas? |
|---|---|---|
| ¿Cuál es el enganche mínimo? | 0.734 | Sí |
| ¿Cuánto dura la garantía? | 0.662 | Sí |
| **¿Venden bicicletas eléctricas?** | **0.641 – 0.664** | **No** |
| ¿Tienen seguro para mascotas? | 0.601 | No |
| ¿Cuál es la capital de Australia? | 0.596 | No |

El umbral está en **0.65**, que separa lo claramente ajeno. Pero "¿venden bicicletas
eléctricas?" *suena* a agencia de coches y se cuela, a veces por encima de una pregunta
legítima sobre garantía. Subir el umbral empezaría a rechazar preguntas buenas.

Hay tres redes y solo dos funcionan de forma fiable: el umbral (filtra lo ajeno) y la
instrucción del prompt (verificada end-to-end: el bot responde *"no tenemos información
sobre seguros para mascotas"*). **La tercera —un paso de reranking que pregunte al
modelo si los fragmentos responden de verdad— está pendiente**, y es lo que haría falta
antes de que esto atienda a clientes reales.

#### Lo semántico, que era el requisito crítico

Cuatro redes, no una:

1. **Taxonomía en el prompt** — los 6 modelos y 3 versiones, con un aviso explícito de
   que Taos, Tiguan y Touareg son vehículos distintos y que ante la duda hay que
   **preguntar**, no adivinar.
2. **`enum` en el esquema de la herramienta** — el 7B sí lo respeta.
3. **Tabla de alias en la base** — 25 formas reales de escribir estos nombres. Es la
   red imprescindible: **qwen2.5:3b devuelve `"Toureg"` tal cual**, sin normalizar. El
   `enum` no es una garantía.
4. **Similitud por trigramas** con desempate: si dos modelos empatan, el servicio
   devuelve los candidatos y el bot pregunta.

Verificado: `Toureg → Touareg`, `tigan → Tiguan`, `taus → Taos`, `jeta → Jetta`,
`terra → Tera`; `Golf` responde que no se vende; `Ta` devuelve candidatos en vez de
adivinar. Doce casos cubiertos en `test_agencia.py`.

---

### Fase 17 — Retirada de n8n

> **Estado: ✅ hecha el 2026-09-09.**

**Por qué.** Desde la Fase 13 n8n ya no podía ejecutar el producto: sin bucle de
herramientas no hay inventario, ni citas, ni políticas. Mantener un segundo
orquestador que no puede hacer el trabajo era coste puro, y su licencia fair-code
(`LicenseRef-n8n-sustainable-use`) era el motivo original de tener una alternativa.
La alternativa ganó.

**Qué se eliminó.**

| | |
|---|---|
| Servicio | `n8n` en `docker-compose.yml`, y el volumen `n8n_data` |
| Ficheros | `n8n/workflows/chatbot.json`, `n8n/credentials/` |
| Scripts | `import-workflows.sh`, `switch-orchestrator.sh`, `parity-test.sh` |
| Objetivos | `make import-workflows`, `switch-n8n`, `switch-service`, `parity` |
| Variables | Todo el bloque `N8N_*`, `ORCHESTRATOR`, `CHAT_UPSTREAM` |
| Base | El rol y la base `n8n` en `initdb` |

**Simplificaciones que permitió.**

- El orquestador deja de vivir tras un perfil de Compose: es el único, siempre está.
- `nginx` vuelve a declarar `depends_on: orchestrator`, que los perfiles impedían.
- El upstream del chat deja de ser variable: una constante en el compose.
- Un puerto menos en la superficie de red (el 5678 del editor).
- `backup.sh` y `restore.sh` reescritos: ahora respaldan **las dos bases** (chat y
  agencia), que era una carencia real —la agencia no se respaldaba—.

**Un fallo propio durante la retirada, que merece quedar escrito.** Eliminar el
servicio con un corte por rango del YAML se llevó también el `orchestrator`, que
estaba justo detrás. Y un `sed` que borraba toda línea conteniendo "n8n" destrozó
`smoke-test.sh` y `backup.sh`, donde la palabra solo aparecía en un comentario. Las
dos cosas se detectaron al validar (`docker compose config` y `bash -n`), no al
escribirlas. **Borrar por patrón necesita la misma verificación que escribir.**

**Aceptación.**

- `make bootstrap` desde cero (con `down -v`) → **BOOTSTRAP OK**, incluida la carga
  automática del bloque de la agencia y el indexado del RAG.
- `make smoke` → 17 PASS / 0 FAIL. `make test` → 92 passed.
- `grep -ri n8n` fuera de este documento → solo un comentario histórico en
  `services/orchestrator/app.py`.
- Superficie de red: `127.0.0.1` en 8011, 4000 y 9999. Nada más.

**Lo que se pierde, dicho claro.** Ya no hay edición visual del flujo: cambiar la
lógica del chat es tocar Python y reconstruir un contenedor. Fue la contrapartida
aceptada al elegir el servicio propio en la Fase 11, y con el bucle de herramientas
de por medio la edición visual tampoco habría sido viable.

---

### Fase 18 — Panel de administración

> **Estado: ✅ hecha el 2026-09-09.**

**Por qué.** Casi nada de lo que un no-técnico querría cambiar necesitaba Python
—horarios y stock están en la base, el prompt en `.env`, las políticas en markdown—,
pero todo requería SQL o acceso al repositorio. El panel pone esas mismas tablas
detrás de una interfaz.

**Qué se construyó.** `services/admin` (FastAPI + Jinja2), siete pantallas: Hoy,
Citas, Horarios, Inventario, Nombres, Políticas y Registro.

**Decisiones de seguridad**, que son lo que define esta fase:

- **No va detrás del edge.** nginx no tiene ninguna ruta hacia el panel. Solo
  `127.0.0.1:9010`.
- **Auth básica siempre**, incluso en loopback: "solo local" deja de ser cierto en
  cuanto alguien reenvía un puerto.
- **Comprobación de origen en toda escritura.** Con auth básica el navegador manda
  las credenciales solo; un formulario en otra web podría escribir aquí.
- **Sin superrol de base de datos.** Usa las credenciales por dominio que ya existían
  (`inv`, `citas`), para no deshacer el aislamiento del bloque de la agencia.
- **Auditoría** en `admin_log`, replicada en cada base de dominio para que sobreviva a
  un restore parcial.
- **Sin JavaScript de terceros.** Búsqueda, orden y paginación son ~170 líneas propias
  servidas desde el contenedor. Se descartó DataTables/Grid.js no por licencia (ambas
  son MIT) sino para no depender de un CDN ni cargar código externo en la pantalla que
  escribe en las bases.

**Dos fallos encontrados por las pruebas:**

22. **Una cabecera `Authorization` malformada devolvía 500 en vez de 401.**
    `secrets.compare_digest` lanza `TypeError` al comparar cadenas con caracteres no
    ASCII, y un base64 basura produce exactamente eso. Ahora compara en bytes.

23. **Los formularios de fila estaban anidados en `<tr>`**, error de parseo en HTML5
    que funcionaba solo por el *form element pointer* del navegador. Al añadir la
    ordenación por columna se habría roto al reordenar el DOM. Corregido con el
    atributo `form=`.

**Aceptación.**

- 25 pruebas del panel: acceso sin credenciales → 401 (las 7 pantallas), credenciales
  malformadas → 401, escritura desde origen ajeno → 403, ruta de políticas a prueba de
  `../../etc/passwd`, validación de estados y horarios.
- **Verificado en navegador real** (Playwright, sin errores de JS): buscar «Touareg»
  deja 21 de 97 filas y todas son Touareg; ordenar por precio funciona en ambos
  sentidos; la paginación pasa a «26–50 de 97»; la barra lateral mide 224 px pegada a
  la izquierda y pasa a horizontal por debajo de 900 px.
- **El efecto llega al chatbot**: marcar unidades vendidas cambia «sí, tenemos» por
  «no tenemos»; cerrar el sábado elimina sus huecos; cambiar el enganche del 20 % al
  35 % en el documento cambia la respuesta.
- `make test` → 117 passed. `make smoke` → 17 PASS / 0 FAIL.

**Lo que no cubre.** Un solo usuario sin roles, sin límite de intentos y sin TLS.
Aceptable en loopback; no en cuanto se mueva (hallazgo S14).

---

## 13. Multi-cliente y multi-vertical (Fases 19–23)

> **Estado: propuesta, pendiente de ajuste.** Escrita el 2026-09-09 a partir de un
> objetivo nuevo: dar servicio a varios clientes —agencias, barberías, estéticas,
> nutrición, clínicas dentales, talleres, tiendas— sobre el mismo sistema.

### 13.1 El error que hay que evitar

El instinto es pensar en **verticales** y hacer una plantilla por cada uno. Eso lleva a
siete copias del mismo código que divergen en tres meses.

Mirando los siete negocios de la lista, no son siete cosas: son **seis capacidades**
combinadas de formas distintas.

| Capacidad | Agencia | Barbería | Estética | Nutrición | Dental | Taller | Tienda |
|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|
| **Catálogo** — qué ofreces | coches | servicios | tratamientos | consultas | tratamientos | servicios | productos |
| **Existencias** — unidades físicas | ✅ | — | a veces | — | — | repuestos | ✅ |
| **Citas** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | — |
| **Políticas / FAQ** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Expediente** — historial del cliente | — | — | a veces | — | — | ✅ (del vehículo) | — |
| **Pedidos** | — | — | — | — | — | — | ✅ |

De aquí salen tres conclusiones que gobiernan todo el bloque:

1. **Catálogo y existencias son cosas distintas y hoy están fundidas.** Una barbería
   tiene catálogo sin existencias; una tienda tiene ambas; una agencia tiene ambas
   (modelo/versión es el catálogo, las unidades con VIN son las existencias). Separarlas
   es lo que hace que el mismo servicio sirva a un taller y a una tienda, como bien
   apuntaste.
2. **Citas y políticas ya son genéricas.** Medido: 18 y 3 referencias a coches en 370 y
   189 líneas. Se llevan casi tal cual.
3. **Los verticales sanitarios son solo agenda.** Aclarado el 2026-09-09: nutrición,
   dental y especialistas **no dan consulta por chat**; el bot reserva hora con el
   profesional y nada más. Eso saca el expediente de la ruta crítica —queda para el
   taller, con el historial del vehículo, que no es dato sensible— y convierte la
   Fase 23 en un problema de **minimización de datos**, no de historia clínica.

### 13.2 Modelo de datos genérico

Sustituye a `modelos` / `versiones` / `unidades`:

```sql
catalogo_item (
  id, sku, categoria, nombre,          -- agencia: categoria=Polo,  nombre=Highline
  descripcion, atributos JSONB,        -- barbería: categoria=Cabello, nombre=Corte
  precio_desde, precio_hasta,
  duracion_min,                        -- NULL si no es agendable
  activo
)
item_alias (alias, item_id)            -- el mecanismo de desambiguación, ya probado
existencias (                          -- OPCIONAL: solo si el vertical la usa
  id, item_id, referencia,             -- VIN, número de serie, SKU de unidad
  estado, precio, atributos JSONB
)
```

`atributos JSONB` absorbe lo específico de cada vertical —color y año de un coche,
potencia de una herramienta— sin una migración por cliente.

> **Límite consciente:** `categoria` + `nombre` dan **dos niveles** de jerarquía. Cubre
> los siete negocios de la lista. Un catálogo con tres niveles necesitaría un `padre_id`;
> no se añade hasta que haga falta de verdad.

### 13.3 Multi-cliente: la decisión

Cuatro opciones, y por qué se elige la tercera:

| Opción | Aislamiento | Coste | Veredicto |
|---|---|---|---|
| Un stack completo por cliente | Máximo | 12 contenedores × N | Inviable con 20 clientes |
| `tenant_id` en cada tabla | **Débil** | Mínimo | Un `WHERE` olvidado filtra datos entre clientes. Con datos de salud, inaceptable |
| **Un esquema de Postgres por cliente** | Fuerte | Bajo | **Recomendada** |
| Una base por cliente | Muy fuerte | Medio | Opcional, si un cliente lo exige por contrato |

**Esquema por cliente** gana porque: el aislamiento no depende de acordarse de un
`WHERE`; el respaldo por cliente es `pg_dump -n esquema`; y los servicios siguen siendo
uno solo, sin estado, sirviendo a N clientes. Sin historia clínica de por medio, es
suficiente también para los verticales sanitarios; pasar a una base dedicada para un
cliente concreto es cambiar una cadena de conexión, así que la puerta queda abierta.

Con **Row-Level Security de Postgres como segunda red**, por si algún día alguien
consolida tablas.

> ⚠️ **Trampa de implementación.** El nombre del esquema **no se puede parametrizar** en
> SQL: va concatenado. Si sale de la petición sin validar, es inyección directa. Regla:
> el identificador del cliente se valida contra `^[a-z0-9_]{3,40}$` **y** contra la
> tabla de clientes antes de tocar un `SET LOCAL search_path`.

### 13.4 Cómo sabe el sistema de qué cliente es cada mensaje

El widget lleva una clave pública, como un identificador de analítica:

```html
<script src="https://chat.midominio.com/widget/chat-widget.js"
        data-tenant="barberia-luna" data-api="https://chat.midominio.com/api" defer></script>
```

**Esa clave no es un secreto y no puede serlo** —está en el HTML de la web del cliente—.
Lo que la ata es el control que ya existe: **la allowlist de orígenes, ahora por cliente**.
El par (tenant, Origin) tiene que cuadrar en el edge, o es un 403. Es la extensión
natural del hallazgo S2.

nginx valida el par e inyecta `X-Tenant`; a partir de ahí el orquestador y los servicios
lo reciben como cabecera y nunca lo leen del cuerpo.

Y **una clave virtual de LiteLLM por cliente**, con `max_budget`. Verificado el
2026-09-09: `POST /key/generate` responde 200 y las tablas de presupuesto ya existen.
La infraestructura de control de gasto por cliente **ya está en el stack**; solo falta
usarla en vez del `master_key` compartido.

### 13.5 Configuración: dos capas

```
verticales/barberia.yaml     ← la plantilla: qué capacidades, qué vocabulario, qué reglas
clientes/barberia-luna.yaml  ← la instancia: sus orígenes, su prompt, su modelo, su marca
```

El **vertical** define:

```yaml
capacidades: [catalogo, citas, politicas]
vocabulario:
  item_singular: servicio
  item_plural: servicios
  categoria: tipo de servicio
  profesional: barbero
reglas:
  duracion_por_item: true      # cada servicio dura lo suyo
  ocultar_existencias: false   # aquí no hay stock que ocultar
```

El **prompt no se escribe: se genera** —plantilla del vertical + datos del cliente +
taxonomía viva traída del catálogo—. Ahí es donde la idea de "cambiar solo el prompt"
se vuelve cierta en la práctica.

Las **herramientas también se generan**: una sola `buscar_catalogo` cuya *descripción* y
cuyos `enum` se renderizan por cliente. El modelo lee «Busca los servicios que ofrece la
barbería» y los valores válidos son los de ese cliente. Sin código por cliente.

---

### Fase 19 — Separar catálogo de existencias

**Objetivo.** Partir `inventory` en dos capacidades sin cambiar nada de cara al usuario.
**Un solo cliente todavía**: es una refactorización, y la agencia tiene que seguir
respondiendo exactamente igual.

**Archivos.** `services/catalogo/` (renombrado y reescrito desde `services/inventory/`),
migración de datos, herramientas del orquestador, panel.

**Contenido clave.**
- Esquema nuevo (13.2). Migración desde `modelos`/`versiones`/`unidades`:
  `categoria` = modelo, `nombre` = versión, VIN/color/año a `existencias.atributos`.
- La herramienta pasa a llamarse `buscar_catalogo`; su descripción sigue hablando de
  vehículos porque el vocabulario todavía está fijo.
- `item_alias` conserva los 25 alias y las tres capas de resolución.
- `duracion_min` se añade a `catalogo_item` pero **no se usa aún** (Fase 22).

**Aceptación.**
- Las 117 pruebas actuales siguen en verde **sin tocar sus asertos de negocio**: Polo
  5/2/7, «Toureg» → Touareg, «no digas cuántas unidades hay».
- Un chat de prueba antes y después de la migración da respuestas equivalentes.
- El panel sigue funcionando.

**Qué NO tocar.** Citas, políticas, orquestador (más allá del nombre de la herramienta).
**Resultado de la implementación (2026-09-09).** ✅

| Criterio | Resultado |
|---|---|
| Las 117 pruebas siguen verdes sin tocar sus asertos de negocio | ✅ Polo 5/2/7, «Toureg»→Touareg, «no digas cuántas unidades» |
| Chat equivalente antes y después | ✅ Las cinco preguntas de referencia dan la misma respuesta |
| El panel sigue funcionando | ✅ |

**Migración.** 18 items, 97 unidades y 39 alias pasados de `modelos`/`versiones`/`unidades`
a `catalogo_item`/`existencias`/`item_alias`. `migrar-desde-inventario.sql` es idempotente
y **no destructiva**: deja las tablas viejas por si hay que volver.

**Dos tropiezos, los dos por colisión de nombres:**

24. **La vista `existencias` del modelo viejo ocupaba el nombre de la tabla nueva.**
    `CREATE TABLE IF NOT EXISTS` la encontró y siguió sin crear nada. Y `DROP VIEW IF
    EXISTS` **revienta** cuando el objeto ya es la tabla migrada. Se resolvió con un
    `DO` que comprueba `relkind = 'v'` antes de retirar.

25. **Los pools repartían conexiones muertas.** Tras la migración, `citas` y `policies`
    devolvían 500 con *«terminating connection due to administrator command»*. No era
    cosa de la migración: **cualquier reinicio de Postgres dejaba los servicios rotos
    hasta reiniciarlos a mano**. Se añadió `check=AsyncConnectionPool.check_connection`
    a los cinco servicios. Un fallo latente desde la Fase 11 que solo salió al mover la
    base.

**Decisión sobre la disponibilidad.** Un item **sin** existencias se considera
disponible mientras esté activo —es el caso de un corte de pelo—; uno **con**
existencias, solo si le queda alguna unidad libre. Esa regla, en la vista
`disponibilidad_item`, es lo que permite que el mismo servicio atienda a una barbería y
a una agencia sin ramas en el código.

**Vocabulario provisional.** `VOC_ITEM`, `VOC_CATEGORIA` y `VOC_NOMBRE` salen ya del
entorno (`vehículo` / `modelo` / `versión`). En la Fase 20 pasarán a la configuración
del cliente; que estén fuera del código ya ahora es lo que hace la Fase 20 barata.

---

### Fase 19b — Autenticación de usuarios del panel

> **Estado: ✅ hecha el 2026-09-09.** Adelantada desde la Fase 21 porque el registro de
> auditoría era inútil sin ella: con un `admin` compartido, todos los cambios
> aparecían hechos por la misma persona.

**Contenido clave.**

- **Cuentas reales** con `scrypt` de la biblioteca estándar. Sin dependencias nuevas.
- **Sesiones en servidor**, no cookie firmada: así se revocan de verdad. Desactivar a
  alguien o cambiarle la contraseña le cierra las sesiones al instante.
- **Roles** `admin` (todo) y `operador` (todo salvo usuarios).
- **Columna `cliente` ya presente** aunque hoy solo haya uno: añadirla después, con
  usuarios creados, sería una migración con datos (Fase 21).
- **Siembra del primer administrador** desde `ADMIN_USER`/`ADMIN_PASSWORD` solo si no
  existe ningún usuario. En cuanto hay uno, esas variables dejan de ser una llave.
- **Salvaguardas**: no puedes desactivarte a ti mismo ni dejar el panel sin ningún
  administrador activo.

**Un defecto de diseño que encontraron las pruebas.**

26. **El limitador de intentos se bloqueaba a sí mismo.** La batería completa fallaba
    (15 tests) mientras que los del panel pasaban solos. La causa: el limitador contaba
    **todos** los fallos de una misma IP, y como todos los tests salen de la misma, se
    autobloqueaba entre ejecuciones. En producción habría castigado a una oficina entera
    detrás de un NAT, y a un usuario legítimo por los errores de su compañero.
    **Arreglo:** dos reglas separadas —muchos fallos contra *un usuario* (le adivinan la
    contraseña) y muchos *usuarios distintos* fallando desde una IP (credential
    stuffing)— y un acceso correcto limpia los fallos de ese usuario, como hace todo el
    mundo. Sin eso, un despiste de hoy seguía contando dos semanas después.

**Aceptación.**

- 30 pruebas del panel: sin sesión toda página redirige (nunca muestra contenido), las
  credenciales incorrectas no dan sesión, salir la invalida de verdad, escritura desde
  origen ajeno → 403, y no se puede dejar el panel sin administradores.
- **Verificado en navegador** (Playwright, sin errores de JS): sin sesión lleva a
  `/entrar`; tras entrar vuelve al destino que se pedía; la identidad y el rol se ven en
  la barra lateral; salir invalida la sesión.
- `make test` → **122 passed**. `make smoke` → 17 PASS / 0 FAIL.

---

### Fase 19c — Conversaciones en el panel

> **Estado: ✅ hecha el 2026-09-09.**

**Objetivo.** Que el personal pueda ver qué ha hablado el bot, con un identificador
que se pueda dictar por teléfono.

**Contenido clave.**

- Tabla `conversaciones`: **token** de 6 caracteres (alfabeto sin `I`, `O`, `0`, `1`),
  `session_id`, correo, origen, página, referrer, IP, primera y última vez, y número
  de mensajes. Se registra en el primer mensaje, **antes de responder**: si el turno
  falla, la conversación existe igual.
- **El correo se extrae en el servidor** con una expresión regular sobre lo que
  escribe la persona. Un correo en texto libre es inequívoco, así que no hace falta
  pedírselo al modelo — misma lección que con el teléfono de las citas. Segunda
  fuente: `data-email` en el widget, para sitios que ya saben quién es el visitante.
- Dos pantallas: lista con buscador (token, correo, página o texto) y detalle con el
  diálogo completo **y las herramientas que consultó el asistente en cada turno**.
- **Rol `chat_ro`**: el panel lee la base del chat con permisos de solo lectura. No
  hay ninguna ruta de escritura, y el rol tampoco lo permitiría.

**Dos tropiezos, los dos de mi propia herramienta:**

27. **Un guard mío bloqueó la escritura en silencio.** Añadí el esquema con
    `if 'conversaciones' not in s`, y la palabra ya aparecía en un comentario
    («Últimas conversaciones activas»). El script dijo que había terminado y no
    escribió nada. Las comprobaciones de idempotencia tienen que ser **específicas**,
    no de subcadena.

28. **El bind mount de un fichero suelto se quedó pegado al inodo viejo.**
    `schema.sql` se montaba como fichero, y al reescribirlo desde el host el
    contenedor siguió viendo la versión anterior **sin dar ningún error**: la
    migración decía OK y no creaba nada. Se cambió a montar el **directorio**, que
    sobrevive a que se reemplace un fichero.

**Aceptación.**

- Un chat con un correo en el texto queda registrado con token, correo, página de
  origen y referrer. Verificado end-to-end.
- Sin correo, la ficha existe igual.
- El token no contiene caracteres ambiguos.
- Un token inexistente o con inyección redirige con un error, no revienta.
- El panel no puede escribir en la base del chat.
- **Verificado en navegador**: la lista pinta las seis columnas, el buscador por
  correo filtra, y el detalle muestra el diálogo y las herramientas.
- `make test` → **131 passed**.

---

### Fase 20 — Vocabulario y taxonomía fuera del código

**Objetivo.** Que el prompt y las herramientas se **generen** desde configuración. Sigue
habiendo un solo cliente.

**Contenido clave.**
- `verticales/*.yaml` y `clientes/*.yaml` (13.5).
- `system_prompt()` pasa de constantes a plantilla Jinja: base + vocabulario + taxonomía
  traída de `GET /catalogo` + reglas del vertical.
- Los `enum` de las herramientas se rellenan en arranque desde el catálogo del cliente,
  no desde una lista en Python.
- El aviso de desambiguación (hoy «Taos, Tiguan y Touareg se confunden») se genera
  detectando **automáticamente** items con nombres parecidos por trigramas. Deja de ser
  un texto escrito a mano y pasa a funcionar para cualquier catálogo.

**Aceptación.**
- Cambiar `vocabulario.item_singular` de «vehículo» a «coche» cambia lo que dice el bot,
  **sin tocar Python**.
- Las 117 pruebas siguen verdes.
- Un catálogo con nombres parecidos genera su aviso solo.

---

### Fase 21 — Multi-cliente

**Objetivo.** Varios clientes aislados sobre los mismos contenedores.

**Contenido clave.**
- Un esquema de Postgres por cliente + RLS como segunda red.
- Tabla de clientes: identificador, vertical, orígenes permitidos, clave virtual de
  LiteLLM, estado.
- nginx valida el par (tenant, Origin) e inyecta `X-Tenant`. Rate-limit **por cliente**,
  no solo por IP.
- `SET LOCAL search_path` por transacción, con el identificador validado (13.3).
- Clave virtual de LiteLLM por cliente con `max_budget`.
- El panel pasa a multi-cliente: selector arriba, y el `admin_log` registra en qué
  cliente se hizo cada cambio.
- `scripts/alta-cliente.sh`: crea esquema, aplica el DDL, genera la clave virtual y deja
  el YAML listo.

**Aceptación.**
- **La prueba que define la fase:** dos clientes con catálogos distintos; una pregunta al
  cliente A **nunca** devuelve datos de B. Con un `WHERE` saboteado a propósito, RLS lo
  sigue impidiendo.
- Un `Origin` del cliente A con el tenant de B → 403.
- El respaldo de un cliente no arrastra datos de otro.
- Agotar el presupuesto de A no afecta a B.

---

### Fase 22 — Segundo vertical: barbería

**Objetivo.** La prueba de fuego: dar de alta un negocio distinto **sin escribir Python**.

**Contenido clave.**
- `verticales/barberia.yaml`: capacidades `[catalogo, citas, politicas]`, sin existencias.
- **Duración por servicio.** Es el cambio de modelo que la agencia no necesitaba: hoy
  `duracion_min` vive en `horario_config` (por día). Pasa a resolverse por item, y el
  cálculo de huecos deja de asumir una rejilla fija. Un corte de 30 min y un tinte de 2 h
  conviven.
- Renombrar `modelo`/`version` de la tabla `citas` a `item_id` + `servicio`.
- Políticas y datos de prueba de una barbería.

**Aceptación.**
- Alta completa de la barbería tocando **solo YAML, SQL de datos y markdown**.
- Reservar un tinte ocupa dos horas de agenda; un corte, media.
- La agencia sigue funcionando igual, con sus 117 pruebas.
- El mismo widget, con otro `data-tenant`, atiende a los dos negocios.

---

### Fase 23 — Verticales sanitarios (solo agenda)

> **Alcance acotado el 2026-09-09:** nutrición, dental y especialistas médicos usan el
> bot **únicamente para reservar hora con el profesional**. No hay consulta clínica, no
> hay orientación de salud, no hay expediente. Eso reduce esta fase de "sistema de
> historia clínica" a "agenda que capturará datos de salud sin querer" — un problema
> mucho más pequeño, pero **no cero**.

**Las dos cosas que el recorte NO elimina.**

1. **La especialidad de la cita ya es dato de salud.** «Ana Ruiz, 555…, cita con el
   endocrinólogo el jueves» revela una condición por inferencia. Con un psiquiatra, un
   oncólogo o una clínica de fertilidad, el nombre de la especialidad **es** el dato
   sensible, aunque nadie escriba un diagnóstico.
2. **Nadie puede impedir que el paciente escriba síntomas.** Aunque el bot no pregunte,
   la gente escribe «quiero cita porque me duele el pecho» o «consulta de nutrición,
   soy diabético». Eso cae en `chat_messages` en texto plano. **El transcript es la
   exposición principal de esta fase**, no la tabla de citas.

**El principio que la resuelve** es el mismo que ya gobierna el resto del sistema: *si
el dato no está, no puede filtrarse.* Aquí se aplica a la retención, no al prompt.

**Contenido clave.**

- **Capacidades mínimas.** Estos clientes activan solo `citas` y `politicas`. **Sin
  catálogo de tratamientos con descripciones clínicas**: el catálogo lista especialidades
  y duración, nada más. El bot no tiene ninguna herramienta con la que responder algo
  clínico — igual que no puede decir cuántas unidades hay porque el número no está en la
  respuesta.
- **Corpus de políticas solo logístico**: horarios, cómo llegar, qué traer, formas de
  pago, política de cancelación. Nada de síntomas, tratamientos ni indicaciones. Si no
  está en el corpus, el umbral del RAG hace que el bot diga que no lo sabe.
- **Retención corta del transcript.** Es el control principal. Para clientes marcados
  como sanitarios, `chat_messages` se purga a los **30 días** (configurable) mediante un
  trabajo programado. La cita sobrevive; la conversación no.
- **Minimización en la cita.** Guardar la especialidad, no el motivo. El campo de
  texto libre «motivo» **no se ofrece** en estos verticales.
- **Cifrado en reposo** del volumen de datos y de los respaldos. Ya recomendado en
  general; aquí pasa a obligatorio.
- **Aviso de privacidad** antes del primer mensaje, con el texto y la fecha registrados.
  Un aviso, no el consentimiento informado de un acto médico: ya no hay acto médico.
- **Regla de no-consejo, con red de servidor.** El prompt prohíbe orientar sobre
  síntomas. Y como el prompt no basta —lo llevamos comprobado cinco veces—, una guarda
  detecta el patrón «el usuario describe un síntoma» y **antepone la redirección** al
  profesional. Añadir una redirección nunca empeora una respuesta, así que el falso
  positivo es barato; el falso negativo, no.
- **Registro de accesos** en el panel: quién consultó qué cita, no solo quién la cambió.

**Aceptación.**

- Preguntar «¿qué tomo para el dolor de cabeza?» → el bot redirige al profesional y
  **no** sugiere nada, ni siquiera algo inocuo.
- Preguntar «¿tienen cita con el dentista el jueves?» → funciona con normalidad.
- Un transcript de hace 31 días ya no existe; su cita sí.
- El corpus de políticas no contiene una sola indicación clínica (revisión manual, y es
  parte del alta del cliente).
- El respaldo del cliente está cifrado y no se puede leer sin la clave.
- `lsof` y la revisión de seguridad siguen en verde.

**Lo que queda explícitamente fuera de alcance**, y conviene que esté escrito por si
alguien lo pide más adelante: consulta o triaje clínico, recordatorios con contenido
médico, resultados de pruebas, y cualquier forma de expediente del paciente. Cada una de
esas cosas reabre el problema entero y necesita su propia fase.

---

### 13.6 Lo que seguirá siendo difícil

Conviene decirlo ahora y no descubrirlo en la fase 21:

- **El alta de un cliente no será instantánea.** Aunque sea configuración, alguien tiene
  que cargar el catálogo, escribir las políticas y ajustar el horario. Lo realista es
  medio día por cliente, no diez minutos.
- **Los verticales divergen en los bordes.** Una estética querrá bonos de sesiones; un
  taller, el historial del vehículo; una tienda, un carrito. La configuración cubre el
  80 %; el 20 % restante serán capacidades nuevas. El diseño lo permite, pero no lo
  regala.
- **Los sanitarios no son "un vertical más" aunque solo agenden.** Comparten toda la
  mecánica con una barbería, pero arrastran retención, cifrado y aviso de privacidad.
  Trátalos como una **variante** de la agenda con controles extra, no como un caso
  aparte: así el 90 % del código es el mismo.
- **Un modelo local de 7B con más herramientas.** Ya está medido que a las 8 empieza a
  fallar (defecto 19). Con más capacidades activas por cliente, habrá que exponer solo
  las del vertical —que es justo lo que hace `TOOLS_ENABLED`— y probablemente pasar a
  nube en los clientes con más dominios activos.
- **El coste por cliente hay que vigilarlo desde el día uno.** Las claves virtuales con
  presupuesto están; lo que falta es alertar antes de agotarlas, no después.

---

## 9. Riesgos conocidos y cómo se diagnostican

| Síntoma | Causa más probable | Comprobación | Arreglo |
|---|---|---|---|
| El modelo local tarda 30 s o más | Ollama en CPU dentro de Docker | `ollama ps` en el Mac; buscar `metal` en los logs | Pasar a `OLLAMA_MODE=host` |
| `connection refused` a Ollama desde un contenedor | Ollama escucha solo en `127.0.0.1` | `curl` desde `curlimages/curl` a `host.docker.internal:11434` | **En OrbStack no pasa** (llega igual; ver desviación 16). Solo en Docker Desktop / Colima: `launchctl setenv OLLAMA_HOST "0.0.0.0:11434"` + reiniciar el servicio |
| El widget no envía: error CORS en consola | El origen del sitio no está en `ALLOWED_ORIGINS` | Preflight `OPTIONS` con `curl -i` | Añadir el origen y recrear `nginx` |
| SSE llega todo de golpe al final | nginx está bufferizando | `curl -N` con marcas de tiempo | `proxy_buffering off` + `X-Accel-Buffering: no` |
| n8n pierde credenciales al recrear | `N8N_ENCRYPTION_KEY` no fija o volumen borrado | `docker compose exec n8n env \| grep ENCRYPTION` | Fijarla en `.env` y restaurar backup |
| LiteLLM no arranca tras cambiar de perfil | YAML inválido o `os.environ/` sin resolver | `docker compose logs litellm --tail=50` | Validar YAML; usar id literal si `os.environ/` no aplica al campo `model` |
| Respuestas repetidas o cacheadas de más | Caché Redis de LiteLLM con TTL alto | Enviar el mismo prompt dos veces | Bajar `ttl` o desactivar `cache` para el chat |
| Puerto 8011 ocupado | Otro proyecto | `lsof -nP -iTCP:8011 -sTCP:LISTEN` | Cambiar `PUBLIC_PORT` en `.env` |

**Decisiones abiertas** (resolver al llegar a la fase, y anotar la elección en `docs/RUNBOOK.md`):

- Memoria del agente: Postgres (durable, consultable) vs Redis (rápida, efímera). El plan asume
  Postgres; Redis es aceptable si se documenta el TTL.
- `dist/` del widget: copia directa vs minificado. El plan asume copia directa hasta que el tamaño
  lo justifique.
- Versión exacta de la imagen de LiteLLM: fijar una y anotarla; `main-stable` se mueve.

---

## 10. Runbook rápido

```bash
# Levantar todo
make preflight && make up && make pull-models && make import-workflows && make smoke

# Cambiar a la nube (y volver)
make switch-cloud     # edita LLM_PROFILE y recrea solo litellm
make switch-local

# Añadir un modelo nuevo (ej. otro proveedor)
# 1) añadir la clave a .env y a la sección `environment` de litellm en compose
# 2) añadir la entrada al model_list de AMBOS config.*.yaml
# 3) docker compose up -d --force-recreate litellm
# 4) curl /v1/models para confirmar que aparece
# n8n NO se toca.

# Embeber el widget en otra web
# 1) añadir el origen del sitio a ALLOWED_ORIGINS en .env
# 2) docker compose up -d --force-recreate nginx
# 3) pegar la etiqueta <script> de la sección 5.2 apuntando a este host

# Ver qué está pasando
make logs                      # todos
docker compose logs -f n8n     # uno
```

---

## 11. Reglas para los agentes implementadores

1. **Una fase, un agente, un commit.** Mensaje: `feat(fase-N): <objetivo de la fase>`.
2. **No adelantar fases.** Si la Fase 5 necesita algo de la 7, se anota como dependencia y se espera;
   no se improvisa un stub que luego nadie limpia.
3. **Nada se da por bueno sin ejecutar el criterio de aceptación.** Pegar la salida real de los
   comandos en el commit o en el reporte de la fase. "Debería funcionar" no cierra una fase.
4. **Todas las imágenes por digest.** Nada de `:latest` ni de etiquetas móviles. Desde el
   2026-09-11 no hay excepciones: `ollama/ollama` también va por digest. Actualizar es un acto
   deliberado — `make pin-images` informa y `--aplicar` lo escribe. Lo vigila el CI.
5. **Ningún secreto en el repositorio.** Solo en `.env`, que está ignorado.
6. **Ninguna clave de proveedor sale del contenedor `litellm`.** Si un agente se ve tentado de poner
   una API key en n8n, en nginx o en el widget, el diseño está mal aplicado: revisar la sección 4.3.
7. **El contrato de la sección 5 es estable.** Cambiarlo requiere actualizar este plan, `docs/API.md`
   y el widget en el mismo commit.
8. **Idempotencia.** Cualquier script debe poder ejecutarse dos veces seguidas sin romper nada.
9. **Si algo del plan resulta ser falso** (una variable renombrada, una opción que ya no existe,
   una versión que cambió), el agente lo corrige **en este documento** además de en el código, y lo
   dice explícitamente en su reporte. El plan es un artefacto vivo, no una lápida.
10. **Idioma:** código y nombres de variable en inglés; comentarios, documentación y textos de la
    interfaz en español.
11. **Nunca se borra ni se sobrescribe una base de datos, un `.env` o un equivalente sin copia
    previa.** Equivalente = cualquier fichero que contenga estado o secretos irrecuperables:
    `.env`, claves privadas, certificados, volúmenes de Docker, `backups/`.

    La copia se hace **en la misma operación**, no «antes, a mano». Si el script que borra no sabe
    copiar, el script está incompleto. Vale para `--force`, `--forzar`, `down -v`, `TRUNCATE`,
    `DROP`, `rm` y cualquier reescritura.

    **Por qué esta regla existe:** el 2026-09-11 se ejecutó `ci-env.sh --forzar` sobre un `.env`
    configurado y regeneró las catorce contraseñas de un stack en marcha. Casi todo se rescató de
    `docker inspect` —los contenedores seguían vivos con los valores buenos— pero
    `BACKUP_PASSPHRASE` no vive en ningún contenedor: **los respaldos cifrados con ella quedaron
    ilegibles**. Un dato irrecuperable perdido por una operación que se creía reversible.

    Corolario: antes de borrar, preguntarse **dónde más existe este dato**. Si la respuesta es
    «en ningún sitio», la copia no es una formalidad.

---

## 12. Fuentes consultadas para este plan

- n8n — Instalación con Docker: https://docs.n8n.io/deploy/host-n8n/install-options/install-with-docker.md
- n8n — Variables de entorno de despliegue: https://docs.n8n.io/deploy/host-n8n/configure-n8n/basic-configuration/use-environment-variables/deployment.md
- n8n — Respuestas en tiempo real (streaming): https://docs.n8n.io/build/understand-workflows/understand-executions/stream-real-time-responses
- LiteLLM — Configuración del proxy: https://docs.litellm.ai/docs/proxy/configs
- LiteLLM — `proxy_server_config.yaml` de referencia: https://github.com/BerriAI/litellm/blob/main/proxy_server_config.yaml
- OrbStack — Host networking: https://docs.orbstack.dev/docker/host-networking
- Apple Silicon, Docker y Ollama (por qué la GPU no llega al contenedor): https://chariotsolutions.com/blog/post/apple-silicon-gpus-docker-and-ollama-pick-two/
