# Replicar este stack en otro entorno

De cero a chat funcionando. Escrito y verificado el **2026-09-09** sobre macOS +
OrbStack; los apartados marcados **Linux** cubren las diferencias en un servidor.

---

## 1. Qué vas a levantar

Doce contenedores, ninguno con puerto público salvo el edge:

| Servicio | Puerto | Para qué |
|---|---|---|
| `nginx` | **8011** (loopback) | Único punto de entrada: demo, widget, `/api/chat` |
| `orchestrator` | interno | Valida, recuerda, decide herramientas, llama al modelo |
| `litellm` | 4000 (loopback) | Gateway de modelos: un nombre estable por delante, cualquier proveedor por detrás |
| `postgres` | interno | Memoria de conversación, errores, llamadas a herramientas |
| `redis` | interno | Caché de completions |
| `demo-site` | interno | Página de prueba con el widget |
| `dozzle` | 9999 (loopback) | Visor de logs en el navegador |
| `agencia-db` | interno | Datos del negocio (3 bases, un rol cada una) |
| `catalogo` | interno | Qué se ofrece y qué unidades hay |
| `appointments` | interno | Citas |
| `policies` | interno | Políticas con RAG (pgvector) |
| `admin` | **9010** (loopback) | Panel para que la agencia ajuste horarios, stock y políticas |

El modelo **no** va en un contenedor: corre en Ollama, en la máquina. El apartado 3
explica por qué.

---

## 2. Requisitos

| | Mínimo | Recomendado |
|---|---|---|
| RAM | 16 GB | 32 GB+ |
| Disco | 30 GB libres | 60 GB |
| Docker | Engine 24+ con Compose v2 | — |
| Python | 3.9+ en el host (solo para los scripts) | — |

El stack en reposo, sin el modelo, ocupa **menos de 700 MB de RAM**. Lo que pesa son
los modelos: ~7 GB en disco.

```bash
docker --version && docker compose version   # ambos deben responder
```

---

## 3. Ollama: el punto donde macOS y Linux difieren

**Esta es la decisión más importante del despliegue.**

### macOS (Apple Silicon) → Ollama **en el host**, obligatorio

Los contenedores en Apple Silicon **no ven la GPU**: Apple no expone una API de GPU
a su motor de virtualización. Un Ollama contenerizado correría solo en CPU y sería
varias veces más lento. Ollama nativo usa Metal.

```bash
# instala Ollama (app o brew) y arráncalo
open -a Ollama                       # o: brew services start ollama
curl -s localhost:11434/api/tags     # debe responder
```

En `.env`:

```
OLLAMA_MODE=host
OLLAMA_BASE_URL=http://host.docker.internal:11434
```

> **En OrbStack no hace falta tocar `OLLAMA_HOST`.** Los contenedores alcanzan un
> servicio del host que escucha en `127.0.0.1`. Con Docker Desktop o Colima puede que
> sí lo necesites:
> `launchctl setenv OLLAMA_HOST "0.0.0.0:11434"` y reiniciar Ollama.
> Hazlo solo si la comprobación del preflight falla: `0.0.0.0` expone Ollama a toda
> la red local.

### **Linux** con GPU NVIDIA → Ollama en contenedor, y va bien

Aquí sí llega la GPU al contenedor (con el NVIDIA Container Toolkit), así que el
stack queda 100 % autocontenido:

```
OLLAMA_MODE=container
OLLAMA_BASE_URL=http://ollama:11434
```

```bash
make up-ollama      # usa docker-compose.ollama.yml
```

### **Linux** sin GPU → funciona, pero mide antes

Solo CPU. Un modelo de 7B puede tardar 20-40 s por respuesta. Opciones: quedarte con
`chat-fast` (3B), o pasar al perfil de nube (apartado 6).

---

## 4. Puesta en marcha

```bash
git clone <repo> chatbot && cd chatbot
cp .env.example .env
```

### 4.1 Genera los secretos — **no te lo salteces**

`.env.example` trae `cambiar-esto` en todas las contraseñas. El preflight se niega a
seguir si los encuentra, pero genéralos bien:

```bash
python3 - <<'PY'
import re, secrets, pathlib
p = pathlib.Path('.env'); s = p.read_text()
for k in ("POSTGRES_PASSWORD","CHATBOT_DB_PASSWORD","LITELLM_DB_PASSWORD",
          "REDIS_PASSWORD","AGENCIA_DB_PASSWORD","INV_DB_PASSWORD",
          "CITAS_DB_PASSWORD","POL_DB_PASSWORD","LITELLM_SALT_KEY",
          "ADMIN_PASSWORD", "CHAT_RO_PASSWORD"):
    s = re.sub(rf"^{k}=.*$", f"{k}={secrets.token_urlsafe(24)}", s, flags=re.M)
s = re.sub(r"^LITELLM_MASTER_KEY=.*$", f"LITELLM_MASTER_KEY=sk-{secrets.token_urlsafe(32)}", s, flags=re.M)
p.write_text(s); print("secretos generados")
PY
chmod 600 .env
```

> Las contraseñas de las bases se leen **al crear el volumen**. Cambiarlas después no
> cambia las de dentro: hay que borrar el volumen o hacer `ALTER ROLE`. Genéralas
> antes del primer arranque.

### 4.2 Decide dónde escucha el puerto público

```
PUBLIC_BIND=127.0.0.1     # solo esta máquina  ← por defecto, y lo correcto para empezar
```

`0.0.0.0` lo abre a toda la red. **No hay autenticación de usuario final**
(`docs/SECURITY.md`, S12): cualquiera en esa red podría usar el chat y gastar tu
cuota de tokens. Si lo abres, pon antes autenticación y TLS.

### 4.3 Ajusta lo que sí depende del sitio

| Variable | Qué es |
|---|---|
| `PUBLIC_BASE_URL` | La URL por la que se sirve. Debe coincidir con lo real |
| `ALLOWED_ORIGINS` | Dominios autorizados a llamar a `/api/chat`, separados por comas |
| `TZ` / `GENERIC_TIMEZONE` | Zona horaria. **Importa**: las citas se calculan con ella |
| `CHAT_SYSTEM_PROMPT` | La personalidad del asistente |
| `COMPOSE_PROFILES` | `agencia` levanta inventario, citas, políticas y el panel. Vacío = solo chat |
| `ADMIN_USER` / `ADMIN_PASSWORD` | **Solo** crean el primer administrador del panel. Después, gestiona las cuentas desde el propio panel |

### 4.4 Arranca

```bash
make bootstrap
```

Un comando que: comprueba el entorno, levanta los servicios, aplica el esquema,
descarga los modelos (~7 GB la primera vez), carga los datos de prueba de la agencia,
indexa las políticas y termina con una prueba de humo. Deja el informe completo en
`logs/bootstrap-report.txt` y debe acabar en **`BOOTSTRAP OK`**.

Es **idempotente**: si algo falla, arréglalo y vuelve a ejecutarlo.

---

## 5. Comprobar que quedó bien

```bash
make smoke     # 17 comprobaciones end-to-end, ~50 s
make test      # 92 pruebas en contenedor, ~40 s
```

Y a mano:

```bash
curl -s http://localhost:8011/healthz                       # ok
curl -s http://localhost:8011/api/chat \
  -H 'Content-Type: application/json' \
  -d '{"sessionId":"prueba","message":"¿Tienen el Tiguan Highline?"}'
```

Abre **http://localhost:8011/** y usa la burbuja de abajo a la derecha. La primera
respuesta tarda 10-20 s porque Ollama carga el modelo en memoria.

### Lista de verificación

- [ ] `BOOTSTRAP OK` en `logs/bootstrap-report.txt`
- [ ] `make smoke` → 17 PASS / 0 FAIL
- [ ] `make test` → 92 passed
- [ ] `lsof -nP -iTCP -sTCP:LISTEN | grep 8011` → **solo** `127.0.0.1:8011` (si elegiste loopback)
- [ ] `.env` en `600` y fuera del control de versiones
- [ ] Un `Origin` no autorizado recibe **403**, no 200
- [ ] El panel (`:9010`) pide usuario y contraseña, y **no** es alcanzable desde el 8011
- [ ] Has creado tu propia cuenta en el panel y cambiado la contraseña inicial

---

## 6. Usar un modelo de nube

Sin GPU, o si quieres más precisión en el flujo de citas (recomendado: el 7B local
falla al encadenar herramientas, ver `docs/PLAN.md`):

```bash
# 1. pon la clave en .env
OPENROUTER_API_KEY=sk-or-...
CLOUD_CHAT_MODEL=openrouter/anthropic/claude-sonnet-4.5

# 2. cambia de perfil
make switch-cloud
```

> **Cuidado con un falso positivo.** En perfil `cloud` **sin** clave, `/api/chat`
> responde `200` igualmente: hay un *fallback* que desvía al modelo local. La única
> señal de qué modelo contestó es el campo `model` de la respuesta.

Ninguna clave de proveedor sale del contenedor `litellm`. Si te ves poniendo una en
otro sitio, el diseño está mal aplicado.

---

## 7. Adaptarlo a una agencia real

Los datos que trae son **ficticios**, generados con semilla fija.

### Inventario

`services/inventory/seed.sql` lo genera `gen_seed.py`. Para datos de verdad,
**sincroniza desde el sistema que ya use la agencia** (DMS/ERP) en vez de teclearlos:
si se teclean, en dos semanas están desactualizados y el chatbot miente con aplomo.

El esquema mínimo es `modelos` → `versiones` → `unidades` (una fila por unidad
física). Si cambias los modelos, actualiza también:

1. `modelo_alias` — cómo escribe la gente cada nombre. **No es opcional**: es la red
   que atrapa "Toureg" cuando el modelo no respeta el `enum`.
2. La taxonomía del prompt en `services/orchestrator/app.py` (`CATALOGO`).
3. Los `enum` de `services/orchestrator/tools/inventario.py`.

### Políticas

Sustituye `docs/politicas/*.md` por las reales y reindexa:

```bash
make ingest-politicas
```

Trocea por encabezados `##`. **No partas por tamaño**: separar una excepción de la
regla que modifica produce respuestas incompletas y peligrosas.

### Horarios de citas

Lo normal es cambiarlos desde el **panel** (`make panel` → Horarios). También se puede
por SQL, que es lo mismo:

```sql
UPDATE horario_config SET apertura='08:00', cierre='20:00', asesores=4
 WHERE dia_semana BETWEEN 1 AND 5;
INSERT INTO excepciones (fecha, cerrado, motivo) VALUES ('2027-01-01', true, 'Año nuevo');
```

Los huecos se **calculan**, así que el cambio surte efecto en la siguiente consulta.

---

## 8. Antes de exponerlo a internet

Está endurecido **para lo que es**: un entorno local. La lista mínima para sacarlo
fuera, en orden, está en `docs/SECURITY.md`. Resumida:

1. **Autenticación en `/api/chat`** (un token por sitio anfitrión) y presupuesto por
   clave virtual en LiteLLM.
2. **TLS** en el edge y `Strict-Transport-Security`.
3. **Autenticación en Dozzle**, o quitarlo: monta el socket de Docker.
4. **Secretos fuera de `.env`**, en un gestor de verdad.
5. **Rate-limit por sesión** además de por IP, y alertas de gasto.
6. **Reranking en el RAG**: el umbral de similitud no es un detector fiable de "no lo
   sé" (`docs/PLAN.md`, límite conocido).

---

## 9. Operación

```bash
make up / down / ps / logs      # ciclo básico
make backup                     # las dos bases, en 0600
make restore                    # destructivo, pide confirmación
make migrate                    # aplica cambios de esquema a un stack ya levantado
make chats / errors / trace     # consola de conversaciones
make logs-ui                    # Dozzle
```

```bash
make panel                      # panel de administración de la agencia
```

`docs/RUNBOOK.md` tiene el detalle tarea por tarea.

---

## 10. Si algo falla en el arranque

| Síntoma | Causa habitual | Qué hacer |
|---|---|---|
| El preflight se niega a seguir | Secretos sin generar | Apartado 4.1 |
| `postgres is unhealthy` | El init falló | `docker compose logs postgres` — el error real está ahí |
| Los contenedores no alcanzan Ollama | Escucha solo en loopback y tu runtime no lo puentea | Apartado 3, nota de `OLLAMA_HOST` |
| `does not support tools` | Un modelo sin *function calling* en la ruta del agente | Usa `qwen2.5:7b-instruct` o superior |
| El chat responde pero no consulta nada | `TOOLS_ENABLED` vacío, o los servicios de dominio caídos | `make ps`; `make errors` |
| Las citas salen a horas raras | `TZ` mal puesta | Cámbiala y recrea `appointments` |
| El RAG no encuentra nada | Faltó indexar | `make ingest-politicas` |

Y el comodín: **`make bootstrap` se puede volver a ejecutar** tantas veces como haga
falta. Si quieres empezar de cero de verdad:

```bash
make down-hard    # DESTRUCTIVO: borra los volúmenes
make bootstrap
```
