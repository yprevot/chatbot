-- ============================================================================
--  Migración Fase 19: modelos/versiones/unidades -> catalogo_item/existencias.
--  Idempotente y no destructiva: deja las tablas viejas intactas por si hay que
--  volver. Se borran a mano cuando el nuevo modelo lleve un tiempo en pie.
-- ============================================================================
DO $$
BEGIN
  IF to_regclass('public.versiones') IS NULL THEN
    RAISE NOTICE 'No hay tablas antiguas: nada que migrar.';
    RETURN;
  END IF;

  -- catalogo_item: categoria = modelo, nombre = version
  INSERT INTO catalogo_item (categoria, nombre, descripcion, atributos,
                             precio_desde, precio_hasta, orden)
  SELECT m.nombre, v.nombre, v.equipamiento,
         jsonb_strip_nulls(jsonb_build_object(
           'motor', v.motor, 'transmision', v.transmision, 'segmento', m.segmento)),
         NULL, NULL, m.orden
  FROM versiones v JOIN modelos m ON m.id = v.modelo_id
  ON CONFLICT (categoria, nombre) DO NOTHING;

  -- existencias: una fila por unidad física; color y año pasan a atributos
  INSERT INTO existencias (item_id, referencia, estado, precio, ubicacion,
                           atributos, ingreso_at)
  SELECT ci.id, u.vin, u.estado, u.precio, u.ubicacion,
         jsonb_build_object('color', u.color, 'anio', u.anio), u.ingreso_at
  FROM unidades u
  JOIN versiones v ON v.id = u.version_id
  JOIN modelos   m ON m.id = v.modelo_id
  JOIN catalogo_item ci ON ci.categoria = m.nombre AND ci.nombre = v.nombre
  ON CONFLICT (referencia) DO NOTHING;

  -- alias de modelo -> alias de categoria
  INSERT INTO item_alias (alias, destino, tipo)
  SELECT a.alias, m.nombre, 'categoria'
  FROM modelo_alias a JOIN modelos m ON m.id = a.modelo_id
  ON CONFLICT (alias) DO NOTHING;

  -- alias de version -> alias de nombre
  INSERT INTO item_alias (alias, destino, tipo)
  SELECT va.alias, va.version_nombre, 'nombre'
  FROM version_alias va
  ON CONFLICT (alias) DO NOTHING;

  RAISE NOTICE 'Migrados % items, % unidades, % alias',
    (SELECT count(*) FROM catalogo_item),
    (SELECT count(*) FROM existencias),
    (SELECT count(*) FROM item_alias);
END
$$;
