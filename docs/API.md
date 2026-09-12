# API de chat

Base pública: `http://localhost:8011/api` (el puerto lo define `PUBLIC_PORT` en `.env`).

Todas las rutas de `/api/` aplican CORS con allowlist (`ALLOWED_ORIGINS`) y rate-limit
por IP (`CHAT_RATE_LIMIT`, por defecto 20 peticiones/minuto con ráfaga de 10).

---

## `POST /api/chat`

Envía un mensaje y devuelve la respuesta completa.

### Petición

```http
POST /api/chat HTTP/1.1
Content-Type: application/json
Origin: https://tu-sitio.com
```

```json
{
  "sessionId": "5f3c8b12-...",
  "message": "¿Cuál es su horario?",
  "meta": {
    "url": "https://tu-sitio.com/precios",
    "referrer": "https://google.com",
    "locale": "es-MX",
    "title": "Precios"
  }
}
```

| Campo | Tipo | Obligatorio | Notas |
|---|---|---|---|
| `sessionId` | string | sí | Identifica la conversación. Máx. 200 caracteres. El widget genera un UUID v4 y lo guarda en `localStorage`. |
| `message` | string | sí | Se recorta a `CHAT_MAX_MESSAGE_CHARS` (4000 por defecto). |
| `meta` | object | no | Contexto para analítica. Cada campo se recorta; se persiste junto al turno. |

### Respuesta `200`

```json
{
  "sessionId": "5f3c8b12-...",
  "reply": "Abrimos de lunes a viernes de 9 a 18 h.",
  "model": "chat-default",
  "finishReason": "stop",
  "truncated": false,
  "usage": { "promptTokens": 312, "completionTokens": 48 }
}
```

`usage.*` puede venir a `null` con algunos proveedores. `truncated` indica que el mensaje
de entrada superaba el límite y se recortó.

### Campo `ui` (opcional)

Cuando el asistente propone opciones concretas —los huecos libres para una cita— la
respuesta incluye además:

```json
{
  "reply": "Estos horarios tengo libres:",
  "ui": {
    "type": "slots",
    "titulo": "Estos son los horarios libres:",
    "opciones": [
      { "id": "2026-09-11T10:00", "label": "jueves 11 sep, 10:00", "valor": "2026-09-11T10:00" }
    ]
  }
}
```

Los tipos son `slots` (elegir un horario) y `acciones` (siguiente paso, p. ej.
«Agendar una cita»). El widget los pinta como botones de llamada a la acción, con su
propio color configurable vía `data-action-color`.

**Es aditivo y opcional.** Un cliente que lo ignore sigue funcionando: el texto de
`reply` describe siempre las mismas opciones. El widget las pinta como botones y, al
pulsar uno, envía su `valor` como siguiente mensaje.

### Errores

Todos comparten la misma forma:

```json
{ "error": { "code": "rate_limited", "message": "Demasiadas peticiones. Intenta de nuevo en un minuto." } }
```

| Código HTTP | `error.code` | Cuándo |
|---|---|---|
| 400 | `invalid_request` | Falta `sessionId` o `message`, o son inválidos |
| 405 | `method_not_allowed` | Método distinto de POST/OPTIONS |
| 413 | `body_too_large` | Cuerpo mayor que `CHAT_MAX_BODY` (16 KB) |
| 403 | `origin_not_allowed` | Vino una cabecera `Origin` que no está en `ALLOWED_ORIGINS`. Los clientes que no mandan `Origin` no se ven afectados. Ver [`SECURITY.md`](SECURITY.md) §S2 |
| 429 | `rate_limited` | Se superó el rate-limit por IP |
| 502 | `upstream_error` | El orquestador o el gateway de modelos fallaron. Queda registrado en `chat_errors` |
| 504 | `upstream_timeout` | El modelo tardó más de 120 s |

---

## `POST /api/chat/stream`

Misma petición, respuesta `text/event-stream` en la que el texto llega por trozos:

```
data: {"delta":"Abrimos "}
data: {"delta":"de lunes "}
data: [DONE]
```

**Estado: la ruta está configurada en nginx pero el workflow de streaming no está activo
por defecto.** Ver [`STREAMING.md`](STREAMING.md). El widget lo detecta y cae automáticamente
a `/api/chat`, así que activarlo o no es transparente para el sitio anfitrión.

---

## `GET /healthz`

Comprueba la **cadena entera**, no solo que nginx esté en pie: pregunta al
orquestador, que a su vez toca Postgres y el gateway. Sin CORS, sin rate-limit.

```json
200  {"status":"ok","postgres":"ok","gateway":"ok"}
503  {"status":"degradado","postgres":"ok","gateway":"error: ConnectError"}
503  {"status":"degradado","detalle":"el orquestador no responde"}
```

Es la ruta que debe vigilar la monitorización: un 200 aquí significa que el chat
**puede contestar**. Hasta el 2026-09-10 devolvía `ok` fijo sin comprobar nada, lo
que daba luz verde con el chat muerto (§S-f de `docs/PENDIENTE.md`).

El resultado se cachea unos segundos (`READYZ_TTL`, 5 s por defecto) para que una
monitorización agresiva no se convierta en carga sobre la base.

> `GET /nginx-alive` existe aparte y solo dice que nginx vive. Lo usa la sonda del
> contenedor: si dependiera de la cadena, una caída de Postgres marcaría nginx
> como enfermo y Compose dejaría de levantar lo que depende de él.

---

## Ejemplos

```bash
# Un turno
curl -s http://localhost:8011/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"sessionId":"demo-1","message":"Hola, ¿qué eres?"}' | jq

# Segundo turno: la memoria va por sessionId
curl -s http://localhost:8011/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"sessionId":"demo-1","message":"¿Qué te acabo de preguntar?"}' | jq -r .reply

# Preflight CORS
curl -si -X OPTIONS http://localhost:8011/api/chat \
  -H 'Origin: http://localhost:8011' \
  -H 'Access-Control-Request-Method: POST' | grep -i access-control
```

---

## Memoria

Cada turno se guarda en la tabla `chat_messages` de la base `chatbot`:

```sql
SELECT role, content, model, created_at
FROM chat_messages
WHERE session_id = 'demo-1'
ORDER BY created_at;

SELECT * FROM chat_sessions ORDER BY last_at DESC LIMIT 20;  -- vista de resumen
```

El orquestador carga los últimos `CHAT_HISTORY_TURNS × 2` mensajes de la sesión como contexto
(20 por defecto, acotado a [2, 50]).

La fila del asistente guarda además, en `meta`, las métricas del turno: `requestId`,
`promptTokens`, `completionTokens`, `latencyMs`, `finishReason` y qué orquestador respondió.
La vista `chat_trace` las expone ya desempaquetadas, y los fallos van a `chat_errors`:

```sql
SELECT * FROM chat_trace  WHERE request_id = '...';  -- o: make trace RID=...
SELECT * FROM chat_recent_errors LIMIT 20;           -- o: make errors
```
