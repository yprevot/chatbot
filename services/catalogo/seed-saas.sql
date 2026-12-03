-- ============================================================================
--  Giro: SAAS B2B (Nébula Cloud CRM — suscripciones en USD sin citas).
--  Se carga mediante:  make giro ARGS=saas   (respalda antes de TRUNCATE).
-- ============================================================================
TRUNCATE existencias, item_alias, catalogo_item RESTART IDENTITY CASCADE;

INSERT INTO catalogo_item
  (sku, categoria, nombre, descripcion, atributos, precio_desde, precio_hasta, duracion_min, orden)
VALUES
  ('CRM-STR', 'CRM Ventas', 'Plan Starter',
   'Gestión de contactos, embudo de ventas básico y correo integrado para equipos pequeños.',
   '{"ciclo": "mensual", "usuarios_incluidos": 3, "api": false, "soporte": "email"}', 29, 29, NULL, 1),
  ('CRM-GRW', 'CRM Ventas', 'Plan Growth',
   'Automatización de secuencias comerciales, reportes personalizados, webhooks y API REST.',
   '{"ciclo": "mensual", "usuarios_incluidos": 10, "api": true, "soporte": "chat prioritario"}', 79, 79, NULL, 2),
  ('CRM-SCL', 'CRM Ventas', 'Plan Scale',
   'Múltiples pipelines, permisos granulares por rol, SSO y SLA del 99.9 %.',
   '{"ciclo": "mensual", "usuarios_incluidos": 25, "api": true, "sso": true, "soporte": "24/7"}', 199, 199, NULL, 3),
  ('AIA-BOT', 'Automatización IA', 'Agente Web IA',
   'Asistente conversacional con RAG sobre documentación propia y captura de prospectos.',
   '{"conversaciones_mes": 2000, "canales": "widget web"}', 49, 49, NULL, 4),
  ('AIA-OMN', 'Automatización IA', 'Suite Omnicanal',
   'Agentes IA en web, correo y mensajería con enrutamiento inteligente a ejecutivos.',
   '{"conversaciones_mes": 10000, "canales": "web, email, mensajería"}', 149, 149, NULL, 5),
  ('ENT-COR', 'Enterprise', 'Plan Corporativo',
   'Instancia dedicada, cumplimiento SOC 2, gerente de cuenta e integraciones a medida.',
   '{"usuarios_incluidos": "ilimitados", "sla": "99.95%", "contrato": "anual"}', 490, 1200, NULL, 6);

INSERT INTO item_alias (alias, destino, tipo) VALUES
  ('starter',       'Plan Starter',      'nombre'),
  ('basico',        'Plan Starter',      'nombre'),
  ('growth',        'Plan Growth',       'nombre'),
  ('intermedio',    'Plan Growth',       'nombre'),
  ('scale',         'Plan Scale',        'nombre'),
  ('avanzado',      'Plan Scale',        'nombre'),
  ('bot',           'Agente Web IA',     'nombre'),
  ('omnicanal',     'Suite Omnicanal',   'nombre'),
  ('corporativo',   'Plan Corporativo',  'nombre'),
  ('dedicado',      'Plan Corporativo',  'nombre'),
  ('crm',           'CRM Ventas',        'categoria'),
  ('ia',            'Automatización IA', 'categoria'),
  ('enterprise',    'Enterprise',        'categoria');
