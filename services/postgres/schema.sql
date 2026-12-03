-- ============================================================================
--  Esquema de la base 'chatbot'. Se aplica en dos sitios:
--    · initdb (primer arranque, volumen vacio) — services/postgres/initdb/01-databases.sh
--    · scripts/migrate.sh (volumenes que ya existen)
--  Por eso TODO aqui es idempotente: se puede aplicar mil veces seguidas.
-- ============================================================================

-- ── Memoria de conversacion ────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS chat_messages (
  id          BIGSERIAL PRIMARY KEY,
  session_id  TEXT        NOT NULL,
  role        TEXT        NOT NULL CHECK (role IN ('user','assistant','system')),
  content     TEXT        NOT NULL,
  model       TEXT,
  meta        JSONB       NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS chat_messages_session_created_idx
  ON chat_messages (session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS chat_messages_created_idx
  ON chat_messages (created_at DESC);

-- Correlacion con el log de nginx: el request_id viaja en la cabecera X-Request-Id
-- y se guarda en meta. Ver docs/PLAN.md, Fase 12.
CREATE INDEX IF NOT EXISTS chat_messages_request_idx
  ON chat_messages ((meta->>'requestId'));

-- ── Errores del chat ───────────────────────────────────────────────────────
-- chat_messages solo guarda turnos con exito; sin esta tabla, un 502 no deja
-- rastro de POR QUE fallo.
CREATE TABLE IF NOT EXISTS chat_errors (
  id          BIGSERIAL PRIMARY KEY,
  request_id  TEXT,
  session_id  TEXT,
  stage       TEXT        NOT NULL,   -- validate | history | model | persist
  http_status INT         NOT NULL,
  error       TEXT        NOT NULL,
  payload     JSONB       NOT NULL DEFAULT '{}'::jsonb,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS chat_errors_created_idx  ON chat_errors (created_at DESC);
CREATE INDEX IF NOT EXISTS chat_errors_session_idx  ON chat_errors (session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS chat_errors_request_idx  ON chat_errors (request_id);

-- ── Vistas de consulta ─────────────────────────────────────────────────────

-- Ultimas conversaciones activas.
CREATE OR REPLACE VIEW chat_sessions AS
SELECT session_id,
       count(*)                                             AS messages,
       min(created_at)                                      AS started_at,
       max(created_at)                                      AS last_at,
       max(model) FILTER (WHERE role = 'assistant')         AS model,
       max(meta->>'url') FILTER (WHERE role = 'user')       AS last_url
FROM chat_messages
GROUP BY session_id;

-- Traza completa de un turno: el mensaje, la respuesta, sus metricas y el error
-- si lo hubo. Todo en una sola consulta y en una sola base — las metricas las
-- graba el orquestador desde la respuesta del gateway, asi no hace falta cruzar
-- con la base de LiteLLM.
CREATE OR REPLACE VIEW chat_trace AS
SELECT m.id,
       m.created_at,
       m.meta->>'requestId'                     AS request_id,
       m.session_id,
       m.role,
       m.content,
       m.model,
       (m.meta->>'promptTokens')::int           AS prompt_tokens,
       (m.meta->>'completionTokens')::int       AS completion_tokens,
       (m.meta->>'latencyMs')::int              AS latency_ms,
       m.meta->>'finishReason'                  AS finish_reason,
       m.meta->>'ip'                            AS ip,
       m.meta->>'url'                           AS url,
       e.stage                                  AS error_stage,
       e.http_status                            AS error_status,
       e.error                                  AS error_message
FROM chat_messages m
LEFT JOIN chat_errors e
       ON e.request_id = m.meta->>'requestId'
      AND e.request_id IS NOT NULL
-- id como desempate: los dos turnos se insertan en la MISMA sentencia y comparten
-- created_at al microsegundo, asi que ordenar solo por fecha los saca en desorden.
ORDER BY m.created_at DESC, m.id DESC;

-- Errores recientes con contexto legible.
CREATE OR REPLACE VIEW chat_recent_errors AS
SELECT e.created_at,
       e.stage,
       e.http_status,
       e.session_id,
       e.request_id,
       left(e.error, 200) AS error
FROM chat_errors e
ORDER BY e.created_at DESC;

-- ── Llamadas a herramientas (Fase 13) ──────────────────────────────────────
-- Sin esto no hay forma de contestar a "¿por que el bot dijo que teniamos un
-- Touareg?". Guarda los argumentos que el MODELO decidio, que es donde estan
-- los errores interesantes.
CREATE TABLE IF NOT EXISTS tool_calls (
  id           BIGSERIAL PRIMARY KEY,
  request_id   TEXT,
  session_id   TEXT,
  iteracion    INT         NOT NULL DEFAULT 0,
  herramienta  TEXT        NOT NULL,
  argumentos   JSONB       NOT NULL DEFAULT '{}'::jsonb,
  estado       TEXT        NOT NULL,     -- ok | caido | timeout | args | desactivada | ...
  latencia_ms  INT,
  error        TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS tool_calls_created_idx ON tool_calls (created_at DESC);
CREATE INDEX IF NOT EXISTS tool_calls_request_idx ON tool_calls (request_id);
CREATE INDEX IF NOT EXISTS tool_calls_estado_idx  ON tool_calls (estado, created_at DESC);

-- Que herramientas se usan, cuanto tardan y cuantas fallan.
CREATE OR REPLACE VIEW tool_usage AS
SELECT herramienta,
       count(*)                                          AS llamadas,
       count(*) FILTER (WHERE estado <> 'ok')            AS fallos,
       round(avg(latencia_ms))                           AS media_ms,
       max(latencia_ms)                                  AS peor_ms,
       max(created_at)                                   AS ultima
FROM tool_calls
GROUP BY herramienta
ORDER BY llamadas DESC;

-- ── Conversaciones (Fase 19c) ──────────────────────────────────────────────
-- Una fila por sesion de chat, con lo que se va sabiendo de quien esta al otro
-- lado. El "token" es un codigo corto y legible para que el personal pueda
-- referirse a una conversacion sin dictar un UUID por telefono.
CREATE TABLE IF NOT EXISTS conversaciones (
  id          BIGSERIAL PRIMARY KEY,
  token       TEXT        NOT NULL UNIQUE,
  session_id  TEXT        NOT NULL UNIQUE,
  -- Lo que se llega a saber. Puede quedarse en NULL: nadie esta obligado a decirlo.
  email       TEXT,
  nombre      TEXT,
  telefono    TEXT,
  -- Desde donde se chatea
  origen      TEXT,
  url         TEXT,
  referrer    TEXT,
  ip          TEXT,
  agente      TEXT,
  primera_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  ultima_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  mensajes    INT         NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS conversaciones_ultima_idx ON conversaciones (ultima_at DESC);
CREATE INDEX IF NOT EXISTS conversaciones_email_idx  ON conversaciones (lower(email));

-- Vista para el panel: la conversacion con su ultimo mensaje, para reconocerla
-- de un vistazo sin abrirla.
CREATE OR REPLACE VIEW conversaciones_panel AS
SELECT c.token, c.session_id, c.email, c.nombre, c.telefono,
       c.origen, c.url, c.referrer, c.ip,
       c.primera_at, c.ultima_at, c.mensajes,
       (SELECT m.content FROM chat_messages m
        WHERE m.session_id = c.session_id AND m.role = 'user'
        ORDER BY m.created_at DESC, m.id DESC LIMIT 1) AS ultimo_mensaje
FROM conversaciones c;

-- Leads comerciales sin cita (modelos B2B, SaaS, cotizaciones, inmobiliaria).
CREATE TABLE IF NOT EXISTS chat_leads (
  id         BIGSERIAL PRIMARY KEY,
  session_id TEXT,
  nombre     TEXT NOT NULL,
  contacto   TEXT NOT NULL,
  interes    TEXT,
  notas      TEXT,
  idem_key   TEXT UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chat_leads_created_idx ON chat_leads (created_at DESC);

-- ── Rol de solo lectura para el panel ──────────────────────────────────────
-- El panel muestra las conversaciones, no las modifica. Darle las credenciales
-- del dueno de la base seria regalarle escritura sin necesitarla.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'chat_ro') THEN
    EXECUTE format('CREATE ROLE chat_ro LOGIN PASSWORD %L',
                   coalesce(current_setting('app.chat_ro_password', true), 'cambiar-esto'));
  END IF;
END
$$;

DO $$ BEGIN
  EXECUTE format('GRANT CONNECT ON DATABASE %I TO chat_ro', current_database());
END $$;
GRANT USAGE ON SCHEMA public TO chat_ro;
GRANT SELECT ON conversaciones, conversaciones_panel, chat_messages, chat_errors,
                chat_sessions, chat_trace, tool_calls, chat_leads TO chat_ro;

-- El esquema lo aplica el superusuario (necesita CREATE ROLE), asi que hay que
-- devolverle la propiedad al rol del dominio o el orquestador no podria escribir.
DO $$
DECLARE obj text; app_user text := coalesce(current_setting('app.chatbot_user', true), 'chatbot');
BEGIN
  FOR obj IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
    EXECUTE format('ALTER TABLE public.%I OWNER TO %I', obj, app_user);
  END LOOP;
  FOR obj IN SELECT viewname FROM pg_views WHERE schemaname='public' LOOP
    EXECUTE format('ALTER VIEW public.%I OWNER TO %I', obj, app_user);
  END LOOP;
  FOR obj IN SELECT sequence_name FROM information_schema.sequences
             WHERE sequence_schema='public' LOOP
    EXECUTE format('ALTER SEQUENCE public.%I OWNER TO %I', obj, app_user);
  END LOOP;
END
$$;
