-- ============================================================================
--  Politicas de la agencia, troceadas y vectorizadas. Idempotente.
-- ============================================================================
CREATE TABLE IF NOT EXISTS fragmentos (
  id         BIGSERIAL PRIMARY KEY,
  documento  TEXT NOT NULL,          -- garantia.md
  titulo     TEXT NOT NULL,          -- titulo legible del documento
  seccion    TEXT NOT NULL,          -- el encabezado bajo el que cae el texto
  contenido  TEXT NOT NULL,
  hash       TEXT NOT NULL UNIQUE,   -- ingesta idempotente: mismo texto, misma fila
  embedding  vector(768),            -- nomic-embed-text
  creado_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS fragmentos_doc_idx ON fragmentos (documento);
-- Con un corpus de politicas (decenas de fragmentos) el escaneo secuencial es
-- mas rapido que un indice aproximado. Se añade ivfflat cuando crezca de verdad.

-- S15 · Patrones de inyeccion detectados en el fragmento (docs/SECURITY.md).
-- Se guarda en la fila y no solo en la respuesta de /ingesta: un aviso que vive
-- en un mensaje pasajero es un aviso que nadie lee. Aqui el panel puede
-- enseñarlo mientras el texto siga publicado.
ALTER TABLE fragmentos ADD COLUMN IF NOT EXISTS avisos TEXT[];

-- Copia previa de los fragmentos retirados, incluida su representación vectorial.
CREATE TABLE IF NOT EXISTS ingesta_respaldos (
  id BIGSERIAL PRIMARY KEY,
  creado_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  fragmento JSONB NOT NULL
);
