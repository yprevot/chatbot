-- ============================================================================
--  Vertical de BARBERÍA. Datos de prueba para el catálogo de pruebas.
--
--  No es un capricho de ejemplo: el plan afirma que el modelo de datos es
--  genérico (Fases 19-22) y eso nunca se habia comprobado fuera de los coches.
--  Un vertical donde el "item" no es un objeto con stock sino un SERVICIO con
--  duracion es justo el que pone a prueba esa afirmacion.
--
--  Se carga SOLO en la base de pruebas (inventario_test). La regla 11 del plan
--  prohibe que un seed con TRUNCATE toque datos reales.
-- ============================================================================
TRUNCATE existencias, item_alias, catalogo_item RESTART IDENTITY CASCADE;

-- Aqui 'categoria' es la familia del servicio y 'nombre' el servicio concreto.
-- Mismas columnas que los coches, otro significado. Eso es lo que se prueba.
--
-- duracion_min SI esta relleno, al reves que en los coches: un corte dura 30
-- minutos y un tinte dos horas. Ver la limitacion F-c en docs/PENDIENTE.md.
INSERT INTO catalogo_item
  (sku, categoria, nombre, descripcion, atributos, precio_desde, precio_hasta, duracion_min, orden)
VALUES
  ('COR-CLA', 'Cabello', 'Corte clásico',
   'Corte a tijera y máquina, lavado y peinado incluidos.',
   '{"con_lavado": true, "profesional": "cualquiera"}', 180, 180, 30, 1),
  ('COR-DEG', 'Cabello', 'Corte degradado',
   'Degradado a máquina con perfilado de contornos.',
   '{"con_lavado": true, "profesional": "senior"}', 220, 260, 45, 2),
  ('COR-NIN', 'Cabello', 'Corte infantil',
   'Para menores de 12 años.',
   '{"con_lavado": false, "edad_max": 12}', 150, 150, 30, 3),
  ('BAR-ARR', 'Barba', 'Arreglo de barba',
   'Perfilado con navaja y aceite hidratante.',
   '{"con_navaja": true}', 140, 140, 20, 4),
  ('BAR-AFE', 'Barba', 'Afeitado clásico',
   'Toalla caliente, navaja y bálsamo.',
   '{"con_navaja": true, "con_toalla": true}', 200, 200, 40, 5),
  ('COL-TIN', 'Color', 'Tinte completo',
   'Coloración completa con producto sin amoniaco.',
   '{"requiere_prueba_alergia": true}', 650, 950, 120, 6),
  ('COL-MEC', 'Color', 'Mechas',
   'Mechas con papel de aluminio y matizado.',
   '{"requiere_prueba_alergia": true}', 900, 1400, 150, 7),
  ('TRA-HID', 'Tratamiento', 'Hidratación capilar',
   'Mascarilla y masaje de cuero cabelludo.',
   '{}', 300, 300, 45, 8);

-- Como lo pide la gente frente a como se llama en el catalogo. Mismo mecanismo
-- que los alias de modelos de coche: 'Tigan' -> 'Tiguan'.
INSERT INTO item_alias (alias, destino, tipo) VALUES
  ('fade',          'Corte degradado', 'nombre'),
  ('degradado',     'Corte degradado', 'nombre'),
  ('rapado',        'Corte clásico',   'nombre'),
  ('pelado',        'Corte clásico',   'nombre'),
  ('corte de pelo', 'Corte clásico',   'nombre'),
  ('afeitado',      'Afeitado clásico','nombre'),
  ('teñir',         'Tinte completo',  'nombre'),
  ('tinte',         'Tinte completo',  'nombre'),
  ('mechitas',      'Mechas',          'nombre'),
  ('pelo',          'Cabello',         'categoria'),
  ('barba',         'Barba',           'categoria'),
  ('color',         'Color',           'categoria')
ON CONFLICT (alias) DO NOTHING;

-- Una barberia NO tiene unidades fisicas: no hay stock que contar, hay agenda.
-- 'existencias' se queda vacia a proposito, y esa es media prueba: el catalogo
-- tiene que funcionar sin ella.
