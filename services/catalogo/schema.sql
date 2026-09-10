-- ============================================================================
--  Catálogo y existencias. Genérico: sirve a una agencia, una barbería, un
--  taller o una tienda. Ver docs/PLAN.md §13.
--
--  La distinción que sostiene todo el diseño:
--    catalogo_item  = QUÉ ofreces      (un Polo Highline, un corte de pelo)
--    existencias    = UNIDADES físicas (este coche con este VIN)
--  Una barbería tiene lo primero y no lo segundo. Una tienda tiene ambos.
--  Idempotente.
-- ============================================================================

-- El modelo antiguo tenía una VISTA llamada 'existencias'; ahora ese nombre lo
-- necesita una TABLA. Se retira solo si de verdad es una vista: un DROP VIEW a
-- secas revienta cuando ya se migró y el objeto es la tabla nueva.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE c.relname = 'existencias' AND c.relkind = 'v'
               AND n.nspname = current_schema()) THEN
    EXECUTE 'DROP VIEW existencias CASCADE';
    RAISE NOTICE 'Retirada la vista antigua existencias';
  END IF;
END
$$;

CREATE TABLE IF NOT EXISTS catalogo_item (
  id           BIGSERIAL PRIMARY KEY,
  sku          TEXT UNIQUE,
  categoria    TEXT NOT NULL,          -- agencia: Polo    · barbería: Cabello
  nombre       TEXT NOT NULL,          -- agencia: Highline · barbería: Corte
  descripcion  TEXT,
  -- Lo específico de cada vertical, sin una migración por cliente:
  -- coches -> {"motor": "...", "transmision": "..."}
  atributos    JSONB NOT NULL DEFAULT '{}'::jsonb,
  precio_desde NUMERIC(12,2),
  precio_hasta NUMERIC(12,2),
  -- NULL si el item no se agenda. Un corte dura 30 min; un coche no "dura".
  duracion_min SMALLINT CHECK (duracion_min IS NULL OR duracion_min BETWEEN 5 AND 480),
  orden        SMALLINT NOT NULL DEFAULT 0,
  activo       BOOLEAN  NOT NULL DEFAULT true,
  UNIQUE (categoria, nombre)
);

CREATE INDEX IF NOT EXISTS catalogo_activo_idx ON catalogo_item (activo, orden);

-- Unidades físicas. OPCIONAL: solo la usan los verticales que manejan stock.
CREATE TABLE IF NOT EXISTS existencias (
  id         BIGSERIAL PRIMARY KEY,
  item_id    BIGINT NOT NULL REFERENCES catalogo_item(id) ON DELETE CASCADE,
  referencia TEXT NOT NULL UNIQUE,     -- VIN, número de serie, SKU de unidad
  estado     TEXT NOT NULL DEFAULT 'disponible'
             CHECK (estado IN ('disponible','apartado','vendido','en_transito')),
  precio     NUMERIC(12,2),
  ubicacion  TEXT,
  -- coches -> {"color": "Blanco Puro", "anio": 2026}
  atributos  JSONB NOT NULL DEFAULT '{}'::jsonb,
  ingreso_at DATE NOT NULL DEFAULT CURRENT_DATE
);

CREATE INDEX IF NOT EXISTS existencias_item_idx  ON existencias (item_id, estado);
CREATE INDEX IF NOT EXISTS existencias_color_idx ON existencias ((lower(atributos->>'color')));

-- El mecanismo de desambiguación, ya probado con Taos/Tiguan/Touareg.
-- Ahora aplica a cualquier nombre: "degradado" -> "Corte fade".
CREATE TABLE IF NOT EXISTS item_alias (
  alias   TEXT PRIMARY KEY,
  destino TEXT NOT NULL,               -- categoría o nombre canónico
  tipo    TEXT NOT NULL DEFAULT 'categoria' CHECK (tipo IN ('categoria','nombre'))
);

-- ── Vista de disponibilidad ────────────────────────────────────────────────
-- Un item SIN existencias se considera disponible si está activo: es el caso de
-- los servicios (un corte de pelo siempre "hay"). Un item CON existencias lo
-- está solo si le queda alguna unidad libre.
CREATE OR REPLACE VIEW disponibilidad_item AS
SELECT i.id, i.categoria, i.nombre, i.descripcion, i.atributos, i.duracion_min, i.orden,
       count(e.id)                                              AS unidades_total,
       count(e.id) FILTER (WHERE e.estado = 'disponible')        AS unidades_libres,
       (count(e.id) = 0 OR count(e.id) FILTER (WHERE e.estado = 'disponible') > 0)
                                                                 AS disponible,
       coalesce(min(e.precio) FILTER (WHERE e.estado='disponible'), i.precio_desde) AS precio_desde,
       coalesce(max(e.precio) FILTER (WHERE e.estado='disponible'), i.precio_hasta) AS precio_hasta,
       array_remove(array_agg(DISTINCT e.atributos->>'color')
                    FILTER (WHERE e.estado='disponible'), NULL)   AS colores
FROM catalogo_item i
LEFT JOIN existencias e ON e.item_id = i.id
WHERE i.activo
GROUP BY i.id;
