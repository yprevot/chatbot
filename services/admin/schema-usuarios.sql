-- ============================================================================
--  Identidad del panel. Solo en la base 'citas'.
--
--  La columna 'cliente' ya está aquí aunque hoy solo haya uno: añadirla después,
--  con usuarios creados, sería una migración con datos. Ver docs/PLAN.md, Fase 21.
-- ============================================================================

CREATE TABLE IF NOT EXISTS usuarios (
  id         BIGSERIAL PRIMARY KEY,
  cliente    TEXT NOT NULL DEFAULT 'default',   -- multi-cliente (Fase 21)
  usuario    TEXT NOT NULL,
  nombre     TEXT NOT NULL,
  -- scrypt$n$r$p$salt_hex$hash_hex — de la biblioteca estándar, sin dependencias
  clave      TEXT NOT NULL,
  rol        TEXT NOT NULL DEFAULT 'operador' CHECK (rol IN ('admin','operador')),
  activo     BOOLEAN NOT NULL DEFAULT true,
  ultimo_acceso TIMESTAMPTZ,
  creado_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (cliente, usuario)
);

-- Sesiones en servidor, no en una cookie firmada: así se pueden revocar de verdad
-- (desactivar a alguien lo echa al instante, no cuando caduque su token).
CREATE TABLE IF NOT EXISTS sesiones (
  token_hash TEXT PRIMARY KEY,          -- sha256 del token; el token no se guarda
  usuario_id BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
  ip         TEXT,
  agente     TEXT,
  creada_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  expira_at  TIMESTAMPTZ NOT NULL,
  ultima_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sesiones_usuario_idx ON sesiones (usuario_id);
CREATE INDEX IF NOT EXISTS sesiones_expira_idx  ON sesiones (expira_at);

-- Intentos fallidos, para poder bloquear. En tabla y no en memoria: un reinicio
-- del contenedor no debe regalar intentos nuevos.
CREATE TABLE IF NOT EXISTS intentos_login (
  id        BIGSERIAL PRIMARY KEY,
  usuario   TEXT NOT NULL,
  ip        TEXT,
  exito     BOOLEAN NOT NULL,
  creado_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS intentos_idx ON intentos_login (usuario, creado_at DESC);
