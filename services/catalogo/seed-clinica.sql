-- ============================================================================
--  Giro: CLÍNICA DENTAL (Clínica Dental Sonrisa).
--  Se carga mediante:  make giro ARGS=clinica   (respalda antes de TRUNCATE).
-- ============================================================================
TRUNCATE existencias, item_alias, catalogo_item RESTART IDENTITY CASCADE;

INSERT INTO catalogo_item
  (sku, categoria, nombre, descripcion, atributos, precio_desde, precio_hasta, duracion_min, orden)
VALUES
  ('DEN-LIM', 'Prevención', 'Limpieza dental',
   'Profilaxis con ultrasonido, pulido dental y revisión general.',
   '{"incluye_radiografia": false, "anestesia": "no requerida"}', 750, 950, 45, 1),
  ('DEN-REV', 'Prevención', 'Revisión y diagnóstico',
   'Valoración clínica completa con plan de tratamiento por escrito.',
   '{"incluye_radiografia": true, "especialista": "odontología general"}', 450, 450, 30, 2),
  ('DEN-FLU', 'Prevención', 'Aplicación de flúor',
   'Barniz de flúor remineralizante para prevención de caries.',
   '{"apto_ninos": true}', 400, 400, 20, 3),
  ('DEN-ORT', 'Ortodoncia', 'Ortodoncia metálica',
   'Colocación inicial de brackets metálicos convencionales.',
   '{"mensualidades": "12 a 24 meses", "incluye_estudio": false}', 5500, 7500, 90, 4),
  ('DEN-ALI', 'Ortodoncia', 'Alineadores transparentes',
   'Sistema de férulas removibles transparentes con escaneo 3D.',
   '{"removible": true, "estudio_3d": true}', 24000, 38000, 60, 5),
  ('DEN-BLA', 'Estética', 'Blanqueamiento LED',
   'Sesión en consultorio con gel desensibilizante y lámpara LED.',
   '{"sesiones": 1, "sensibilidad": "baja"}', 3200, 3800, 60, 6),
  ('DEN-RES', 'Estética', 'Resina estética',
   'Restauración del color natural del diente sin amalgama.',
   '{"anestesia": "local", "garantia_meses": 12}', 1100, 1600, 45, 7),
  ('DEN-URG', 'Urgencias', 'Consulta de urgencia',
   'Atención prioritaria para dolor agudo, inflamación o fractura dental.',
   '{"prioridad": "alta", "mismo_dia": true}', 650, 650, 30, 8),
  ('DEN-EXT', 'Urgencias', 'Extracción simple',
   'Extracción no quirúrgica con anestesia local e indicaciones postoperatorias.',
   '{"anestesia": "local", "quirurgica": false}', 1400, 1900, 45, 9);

INSERT INTO item_alias (alias, destino, tipo) VALUES
  ('limpieza',      'Limpieza dental',           'nombre'),
  ('profilaxis',    'Limpieza dental',           'nombre'),
  ('revision',      'Revisión y diagnóstico',    'nombre'),
  ('valoracion',    'Revisión y diagnóstico',    'nombre'),
  ('fluor',         'Aplicación de flúor',       'nombre'),
  ('brackets',      'Ortodoncia metálica',       'nombre'),
  ('frenos',        'Ortodoncia metálica',       'nombre'),
  ('invisalign',    'Alineadores transparentes', 'nombre'),
  ('alineadores',   'Alineadores transparentes', 'nombre'),
  ('blanqueo',      'Blanqueamiento LED',        'nombre'),
  ('blanqueamiento','Blanqueamiento LED',        'nombre'),
  ('caries',        'Resina estética',           'nombre'),
  ('tapadura',      'Resina estética',           'nombre'),
  ('dolor',         'Consulta de urgencia',      'nombre'),
  ('emergencia',    'Consulta de urgencia',      'nombre'),
  ('sacar muela',   'Extracción simple',         'nombre'),
  ('prevencion',    'Prevención',                'categoria'),
  ('ortodoncia',    'Ortodoncia',                'categoria'),
  ('estetica',      'Estética',                  'categoria'),
  ('urgencias',     'Urgencias',                 'categoria');
