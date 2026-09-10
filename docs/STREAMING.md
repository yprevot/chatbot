# Respuestas token a token (SSE)

**Estado: la infraestructura está lista; el streaming no está activo.**

Qué ya está hecho:

- `nginx` tiene `location = /api/chat/stream` configurado con `proxy_buffering off`,
  `X-Accel-Buffering: no`, `gzip off` y timeouts largos — sin eso el navegador no
  vería nada hasta el final.
- El widget tiene la rama de streaming (`data-stream="true"`), lee el cuerpo por
  trozos, entiende `data: {"delta":"…"}` y `data: [DONE]`, y **cae automáticamente a
  `/api/chat`** si la respuesta no es `text/event-stream` o si el primer trozo tarda
  más de 10 s.

Lo que falta es que el orquestador emita SSE. Hoy `CHAT_STREAM_UPSTREAM` apunta a su
endpoint síncrono, así que el widget cae al modo normal y el usuario no nota nada.

## Cómo activarlo

En `services/orchestrator/app.py`, añadir un `POST /chat/stream` que:

1. Haga lo mismo que `/chat` hasta construir el payload.
2. Llame al gateway con `"stream": true` y consuma el `text/event-stream`.
3. Reemita cada trozo como `data: {"delta": "..."}` y cierre con `data: [DONE]`.
4. Persista el turno **al terminar**, con el texto completo.

Dos avisos que salieron al construir el resto del sistema:

- **El bucle de herramientas no encaja con el streaming tal cual.** No se puede
  empezar a emitir texto antes de saber si el modelo va a pedir una herramienta. Lo
  razonable: hacer la primera vuelta sin emitir y empezar a transmitir solo en la
  respuesta final.
- **Las guardas de servidor dejan de poder actuar.** Una vez emitido un trozo, no se
  puede desmentir. La verificación de datos inventados (ver `docs/PLAN.md`) tendría
  que hacerse **antes** de abrir el flujo, no después.

Verificación, cuando esté:

```bash
curl -N http://localhost:8011/api/chat/stream \
  -H 'Content-Type: application/json' \
  -d '{"sessionId":"s","message":"Cuéntame algo largo"}'
```

Debe imprimirse de forma incremental, no de golpe al final.
