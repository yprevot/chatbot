-- Horario Bistró La Terraza: doble turno (comida 13:00-17:00 y cena 19:00-23:00), lunes cerrado, 6 mesas por bloque de 90 min.
ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS apertura_2 TIME;
ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS cierre_2 TIME;

INSERT INTO horario_config (dia_semana, abierto, apertura, cierre, apertura_2, cierre_2, duracion_min, asesores)
VALUES (0, true,  '13:00', '18:00', NULL,    NULL,    90, 6),
       (1, false, '00:00', '00:00', NULL,    NULL,    90, 0),
       (2, true,  '13:00', '17:00', '19:00', '23:00', 90, 6),
       (3, true,  '13:00', '17:00', '19:00', '23:00', 90, 6),
       (4, true,  '13:00', '17:00', '19:00', '23:00', 90, 6),
       (5, true,  '13:00', '17:00', '19:00', '23:30', 90, 8),
       (6, true,  '13:00', '17:00', '19:00', '23:30', 90, 8)
ON CONFLICT (dia_semana) DO UPDATE SET
  abierto = EXCLUDED.abierto,
  apertura = EXCLUDED.apertura,
  cierre = EXCLUDED.cierre,
  apertura_2 = EXCLUDED.apertura_2,
  cierre_2 = EXCLUDED.cierre_2,
  duracion_min = EXCLUDED.duracion_min,
  asesores = EXCLUDED.asesores;
