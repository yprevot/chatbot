# Chatbot embebible — reglas del proyecto

Chatbot embebible sobre Docker Compose: nginx → orquestador (FastAPI) → LiteLLM →
Ollama, con inventario, citas y políticas (RAG). El plan completo está en
`docs/PLAN.md`; lo pendiente, en `docs/PENDIENTE.md`.

---

## 1 · Nunca borres datos sin copia previa

**Nunca borres ni sobrescribas una base de datos, un `.env` o un equivalente sin
hacer antes una copia.**

«Equivalente» es cualquier fichero con estado o secretos irrecuperables: `.env`,
claves privadas, certificados, volúmenes de Docker, `backups/`.

- La copia se hace **en la misma operación**, no «antes, a mano». Si el script
  que borra no sabe copiar, el script está incompleto.
- Aplica a `--force`, `--forzar`, `down -v`, `TRUNCATE`, `DROP`, `rm` y a
  cualquier reescritura, incluida la que parezca reversible.
- Antes de borrar, pregúntate **dónde más existe este dato**. Si la respuesta es
  «en ningún sitio», la copia no es una formalidad.

**Por qué existe esta regla.** El 2026-09-11 se ejecutó `ci-env.sh --forzar`
sobre un `.env` configurado y regeneró las catorce contraseñas de un stack en
marcha. Casi todo se rescató de `docker inspect` —los contenedores seguían vivos
con los valores buenos— pero `BACKUP_PASSPHRASE` no vive en ningún contenedor:
los respaldos cifrados con ella quedaron ilegibles para siempre. Un dato
irrecuperable perdido por una operación que se creía reversible.

Herramientas que ya respetan la regla: `scripts/ci-env.sh` (copia a
`.env.bak-<fecha>`), `scripts/restore.sh --verificar` (restaura en una base
desechable en vez de sobre la real).

---

## 2 · Cómo se trabaja aquí

- **Nada se da por bueno sin ejecutarlo.** Pega la salida real del comando.
  «Debería funcionar» no cierra nada.
- **Los fallos del modelo se arreglan en el servidor, no en el prompt.** Es la
  lección repetida del proyecto: cuando el modelo se inventa un código de cita,
  rellena un opcional con `"null"` o ignora una regla, la solución que aguanta es
  una guarda en el código. Pedírselo mejor al prompt no es determinista.
- **Idempotencia.** Cualquier script debe poder ejecutarse dos veces seguidas.
- **Ningún secreto en el repositorio.** Solo en `.env`, que está ignorado.
- **Ninguna clave de proveedor sale del contenedor `litellm`.** Cada servicio usa
  su clave virtual (`make gateway-keys`), no la master key.
- **Todas las imágenes por digest.** Sin excepciones; `make pin-images` informa.
- **Idioma:** código y variables en inglés; comentarios, documentación e interfaz
  en español.

Las reglas completas, con su contexto, en `docs/PLAN.md` §11.

---

## 3 · Comandos

```bash
make up                 # levanta el stack        make smoke     # 17 comprobaciones
make test               # 168 pruebas             make test-widget  # navegador real
make backup             # respaldo cifrado        make restore-verificar
make gasto              # gasto vs presupuesto    make retencion
make gateway-keys       # claves por servicio     make pin-images
```

`make help` lista los objetivos.

**Identidad visual.** El logo vive en `assets/logo.svg` (azul, público) y
`assets/logo-panel.svg` (verde, panel). Mismo dibujo, distinto color: a 16 px en
la barra de pestañas de macOS lo único que se distingue es el color, y hay que
saber de un vistazo cuál es el panel. Los PNG se generan con `make iconos`
—rasteriza con el Chromium del servicio `browser`, sin dependencias nuevas— y
`ARGS=--instalar` los copia a los dos servicios. **No edites los PNG a mano:** se
regeneran y se pierde el cambio.

---

## 4 · Trampas conocidas

Cosas que ya han costado una tarde. Si algo no cuadra, mira aquí primero.

- **`make test` no es determinista del todo.** Las pruebas marcadas `slow`
  invocan al modelo; las de reranking dependen de su juicio. Un fallo aislado en
  esas no es necesariamente una regresión — repítelo antes de investigar.
- **La caché de LiteLLM invalida las mediciones.** Cachea completions 300 s en
  Redis: repetir la misma petición devuelve la misma respuesta y una medida
  parece estable cuando es una sola muestra. Usa `"cache": {"no-cache": true}`.
  Señal de alarma: latencias de 0,0 s.
- **El tier gratuito de OpenRouter no aguanta una batería completa.** Medido:
  45 de 82 turnos de `make test` acabaron en el modelo local por cuota agotada.
  El chat no se cae —el repliegue de C-i funciona— pero un «168/168 en nube» no
  significa que 168 corrieran en nube. Míralo con `repliegues_15min`.
- **Los modelos `:free` elegidos son de razonamiento.** Sin
  `reasoning: {enabled: false}` uno devuelve contenido vacío y otro vuelca su
  razonamiento en la respuesta. Está desactivado en `services/litellm/providers.json`.
- **En perfil `cloud` sin clave válida, el chat responde igual.** Se repliega al
  modelo local. El campo `model` de la respuesta devuelve el alias, así que no
  sirve para distinguirlo; mira el log de `litellm` o `repliegues_15min` en
  `/healthz`.
- **Las ráfagas de prueba tienen que ser concurrentes.** Un bucle secuencial
  consume tokens al mismo ritmo al que el rate-limit los repone y nunca lo
  desborda.
- **Usa `sessionId` únicos de verdad** en los scripts de prueba. `$RANDOM`
  colisiona, y entonces una pregunta hereda el historial de la anterior y parece
  que el bot se ha vuelto loco.
- **La demo sirve con CSP.** En las pruebas de navegador, `wait_for_function`
  inyecta código y la CSP lo rechaza. Usa localizadores.
