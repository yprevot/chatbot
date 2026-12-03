-- ============================================================================
--  Agenda de citas. Idempotente.
-- ============================================================================

-- El horario es CONFIGURACION. Los huecos se calculan al vuelo; guardar cada
-- slot del proximo año seria una pesadilla de mantenimiento.
CREATE TABLE IF NOT EXISTS horario_config (
  dia_semana   SMALLINT PRIMARY KEY CHECK (dia_semana BETWEEN 0 AND 6), -- 0 = domingo
  abierto      BOOLEAN  NOT NULL DEFAULT true,
  apertura     TIME     NOT NULL DEFAULT '09:00',
  cierre       TIME     NOT NULL DEFAULT '19:00',
  duracion_min SMALLINT NOT NULL DEFAULT 60 CHECK (duracion_min BETWEEN 15 AND 240),
  -- 0 asesores es valido: es lo que tiene un dia cerrado.
  asesores     SMALLINT NOT NULL DEFAULT 2  CHECK (asesores BETWEEN 0 AND 20)
);

-- Festivos y dias especiales. Pisan a horario_config.
CREATE TABLE IF NOT EXISTS excepciones (
  fecha    DATE PRIMARY KEY,
  cerrado  BOOLEAN NOT NULL DEFAULT true,
  apertura TIME,
  cierre   TIME,
  motivo   TEXT
);

CREATE TABLE IF NOT EXISTS citas (
  id         BIGSERIAL PRIMARY KEY,
  codigo     TEXT        NOT NULL UNIQUE,   -- lo que se le da al usuario
  session_id TEXT,                          -- quien la creo (ver S12 de SECURITY.md)
  nombre     TEXT        NOT NULL,
  telefono   TEXT        NOT NULL,
  inicio     TIMESTAMPTZ NOT NULL,
  fin        TIMESTAMPTZ NOT NULL,
  asesor     SMALLINT    NOT NULL DEFAULT 1,
  modelo     TEXT,
  version    TEXT,
  estado     TEXT        NOT NULL DEFAULT 'activa'
             CHECK (estado IN ('activa','cancelada','completada')),
  motivo_cancelacion TEXT,
  idem_key   TEXT UNIQUE,                   -- reintentos del modelo -> una sola cita
  creada_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (fin > inicio)
);

CREATE INDEX IF NOT EXISTS citas_inicio_idx  ON citas (inicio) WHERE estado = 'activa';
CREATE INDEX IF NOT EXISTS citas_session_idx ON citas (session_id);

-- ── Lo que de verdad impide el doble-booking ───────────────────────────────
-- Comprobar en la aplicacion tiene una ventana de carrera: dos peticiones
-- simultaneas pueden leer "libre" antes de que ninguna escriba. Esto lo cierra
-- en la base, que es el unico sitio donde se puede cerrar de verdad.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'citas_sin_solape') THEN
    ALTER TABLE citas ADD CONSTRAINT citas_sin_solape
      EXCLUDE USING gist (asesor WITH =, tstzrange(inicio, fin) WITH &&)
      WHERE (estado = 'activa');
  END IF;
END
$$;

-- Migracion: la primera version exigia asesores >= 1, lo que impedia registrar un
-- dia cerrado (0 asesores). Se corrige sobre tablas que ya existan.
ALTER TABLE horario_config DROP CONSTRAINT IF EXISTS horario_config_asesores_check;
ALTER TABLE horario_config ADD  CONSTRAINT horario_config_asesores_check
  CHECK (asesores BETWEEN 0 AND 20);

-- Segundo tramo opcional por dia (ej. restaurante con comida y cena, o clinica
-- con horario partido) y campos genericos en citas (personas, notas).
ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS apertura_2 TIME;
ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS cierre_2   TIME;
ALTER TABLE citas ADD COLUMN IF NOT EXISTS personas SMALLINT
  CHECK (personas IS NULL OR personas BETWEEN 1 AND 100);
ALTER TABLE citas ADD COLUMN IF NOT EXISTS notas TEXT;

-- Horario por defecto: lunes a viernes 9-19, sabado 10-14, domingo cerrado.
INSERT INTO horario_config (dia_semana, abierto, apertura, cierre, duracion_min, asesores)
VALUES (0, false, '00:00', '00:00', 60, 0),
       (1, true,  '09:00', '19:00', 60, 2),
       (2, true,  '09:00', '19:00', 60, 2),
       (3, true,  '09:00', '19:00', 60, 2),
       (4, true,  '09:00', '19:00', 60, 2),
       (5, true,  '09:00', '19:00', 60, 2),
       (6, true,  '10:00', '14:00', 60, 1)
ON CONFLICT (dia_semana) DO NOTHING;
