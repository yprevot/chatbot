-- Horario Clínica Dental Sonrisa: L-V 9-19 y sáb 10-14, 3 consultorios, base 30 min (cada tratamiento usa su duracion_min).
ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS apertura_2 TIME;
ALTER TABLE horario_config ADD COLUMN IF NOT EXISTS cierre_2 TIME;

INSERT INTO horario_config (dia_semana, abierto, apertura, cierre, apertura_2, cierre_2, duracion_min, asesores)
VALUES (0, false, '00:00', '00:00', NULL, NULL, 30, 0),
       (1, true,  '09:00', '19:00', NULL, NULL, 30, 3),
       (2, true,  '09:00', '19:00', NULL, NULL, 30, 3),
       (3, true,  '09:00', '19:00', NULL, NULL, 30, 3),
       (4, true,  '09:00', '19:00', NULL, NULL, 30, 3),
       (5, true,  '09:00', '19:00', NULL, NULL, 30, 3),
       (6, true,  '10:00', '14:00', NULL, NULL, 30, 2)
ON CONFLICT (dia_semana) DO UPDATE SET
  abierto = EXCLUDED.abierto,
  apertura = EXCLUDED.apertura,
  cierre = EXCLUDED.cierre,
  apertura_2 = EXCLUDED.apertura_2,
  cierre_2 = EXCLUDED.cierre_2,
  duracion_min = EXCLUDED.duracion_min,
  asesores = EXCLUDED.asesores;
