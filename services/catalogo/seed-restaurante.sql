-- ============================================================================
--  Giro: RESTAURANTE (Bistró La Terraza).
--  Se carga mediante:  make giro ARGS=restaurante   (respalda antes de TRUNCATE).
-- ============================================================================
TRUNCATE existencias, item_alias, catalogo_item RESTART IDENTITY CASCADE;

INSERT INTO catalogo_item
  (sku, categoria, nombre, descripcion, atributos, precio_desde, precio_hasta, duracion_min, orden)
VALUES
  ('ENT-CAR', 'Entradas', 'Carpaccio de res',
   'Láminas finas de filete con alcaparras, arúgula, parmesano y aceite de oliva.',
   '{"porciones": "1 persona", "sin_gluten": true, "vegetariano": false}', 245, 245, NULL, 1),
  ('ENT-BUR', 'Entradas', 'Burrata con jitomate',
   'Burrata fresca sobre jitomates rostizados, pesto de albahaca y pan rústico.',
   '{"porciones": "para compartir", "vegetariano": true}', 260, 260, NULL, 2),
  ('ENT-SOP', 'Entradas', 'Sopa de cebolla',
   'Caldo tradicional gratinado con queso gruyère y crutones artesanales.',
   '{"porciones": "1 persona", "vegetariano": false}', 175, 175, NULL, 3),
  ('PLA-SAL', 'Platos fuertes', 'Salmón a la parrilla',
   'Lonja de salmón noruego con puré de coliflor, espárragos y salsa de limón.',
   '{"sin_gluten": true, "vegetariano": false, "termino": "a elegir"}', 420, 420, NULL, 4),
  ('PLA-FIL', 'Platos fuertes', 'Filete mignon',
   'Corte de res de 250 g en reducción de vino tinto con papas trufadas.',
   '{"gramaje": "250 g", "sin_gluten": true, "vegetariano": false}', 540, 580, NULL, 5),
  ('PLA-RIS', 'Platos fuertes', 'Risotto de hongos',
   'Arroz arborio cremoso con mezcla de setas, aceite de trufa y parmesano.',
   '{"vegetariano": true, "sin_gluten": true}', 340, 340, NULL, 6),
  ('POS-TIR', 'Postres', 'Tiramisú clásico',
   'Bizcocho artesanal remojado en espresso con crema de mascarpone y cacao.',
   '{"vegetariano": true, "contiene_lacteos": true}', 165, 165, NULL, 7),
  ('POS-CHO', 'Postres', 'Pastel de chocolate',
   'Bizcocho tibio de cacao al 70 % con helado de vainilla de Papantla.',
   '{"vegetariano": true, "contiene_nueces": false}', 180, 180, NULL, 8),
  ('BEB-LIM', 'Bebidas', 'Limonada de hierbabuena',
   'Limón amarillo fresco, hierbabuena machacada y agua mineral o natural.',
   '{"sin_alcohol": true, "vegano": true}', 85, 85, NULL, 9),
  ('BEB-VIN', 'Bebidas', 'Vino de la casa',
   'Copa de tinto o blanco selección del sommelier (150 ml).',
   '{"copa_ml": 150, "solo_adultos": true}', 190, 220, NULL, 10);

INSERT INTO item_alias (alias, destino, tipo) VALUES
  ('carpacio',    'Carpaccio de res',        'nombre'),
  ('burrata',     'Burrata con jitomate',    'nombre'),
  ('sopa',        'Sopa de cebolla',         'nombre'),
  ('salmon',      'Salmón a la parrilla',    'nombre'),
  ('pescado',     'Salmón a la parrilla',    'nombre'),
  ('filete',      'Filete mignon',           'nombre'),
  ('corte',       'Filete mignon',           'nombre'),
  ('risoto',      'Risotto de hongos',       'nombre'),
  ('tiramisu',    'Tiramisú clásico',        'nombre'),
  ('chocolate',   'Pastel de chocolate',     'nombre'),
  ('limonada',    'Limonada de hierbabuena', 'nombre'),
  ('vino',        'Vino de la casa',         'nombre'),
  ('entrada',     'Entradas',                'categoria'),
  ('plato fuerte','Platos fuertes',          'categoria'),
  ('postre',      'Postres',                 'categoria'),
  ('bebida',      'Bebidas',                 'categoria');
