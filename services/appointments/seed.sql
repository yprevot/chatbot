-- Excepciones de prueba: un par de festivos mexicanos y un dia de inventario.
INSERT INTO excepciones (fecha, cerrado, motivo) VALUES
  ('2026-09-16', true, 'Día de la Independencia'),
  ('2026-11-02', true, 'Día de Muertos'),
  ('2026-12-25', true, 'Navidad')
ON CONFLICT (fecha) DO NOTHING;

INSERT INTO excepciones (fecha, cerrado, apertura, cierre, motivo) VALUES
  ('2026-09-30', false, '09:00', '13:00', 'Inventario mensual: media jornada')
ON CONFLICT (fecha) DO NOTHING;
