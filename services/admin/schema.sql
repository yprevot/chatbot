-- ============================================================================
--  Panel: usuarios, sesiones y auditoría.
--  Se aplica a la base 'citas' (donde vive la identidad) y la tabla admin_log
--  también a 'catalogo', para que el rastro viva junto a los datos que describe.
--  Idempotente.
-- ============================================================================

CREATE TABLE IF NOT EXISTS admin_log (
  id         BIGSERIAL PRIMARY KEY,
  usuario    TEXT        NOT NULL,
  accion     TEXT        NOT NULL,
  objeto     TEXT,
  antes      JSONB,
  despues    JSONB,
  ip         TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS admin_log_created_idx ON admin_log (created_at DESC);
