# Estabilización del chatbot — 6 de octubre de 2026

Cambios aplicados sobre la revisión local. La validación usa Docker Compose y
Ollama nativo; las reservas de prueba van a `citas_test`.

## Correcciones

| Problema comprobado | Comportamiento corregido |
|---|---|
| La base de agencia consumía variables `INV_DB_*` ausentes | Inicializa catálogo con `CAT_DB_*` y crea las extensiones de cada dominio |
| El primer arranque intentaba crear `chat_ro` sin privilegios | Aplica el esquema como superusuario y devuelve la propiedad al rol de aplicación; contraseña y base parametrizadas |
| El historial invertía usuario/asistente con fechas iguales | Orden estable por `created_at, id` |
| Stock, colores y precios sin consulta o inventados tras consultar | Consulta de respaldo y renderizado de los hechos a partir del resultado real del catálogo; ficha envía los filtros correctos |
| Negaciones y fechas ignoradas al abrir agenda | Bloquea reservas rechazadas, filtra día/hora y pide aclaración cuando no resuelve la fecha; no sustituye fechas pasadas por hoy |
| Nombres aceptados por subcadenas, con apellidos inventados | Exige todos los componentes del nombre en palabras completas del usuario |
| El modelo afirmaba reservar sin ejecutar la herramienta | Confirmación explícita con horario y datos del usuario ejecutada por el servidor; selección sola pide datos; código y resultado proceden de la agenda |
| CSRF por coincidencia parcial del host | Compara esquema, host y puerto, también al iniciar sesión |
| El límite del bucle omitía la respuesta final | Última petición al modelo sin herramientas, después de ejecutar como máximo el límite configurado |
| Alias locales fijados a modelos distintos de `.env` | Todos los alias locales utilizan los modelos configurados, incluidos los usados en CI |
| Datos de contacto y auditoría fuera de la retención | Purga por dominio, simulación y respaldo previo; protege conversaciones con mensajes restantes y citas futuras |
| Horas como `99:00` provocaban un 500 del panel | Valida formato y rango antes de escribir |
| Saludo doble del widget | Inicializa el estado de montaje antes de su primera ejecución; fuente y distribución actualizadas |

También se conserva el catálogo al repetir bootstrap, se propagan fallos del
arranque y emisión de claves, se corrige `down-hard`, se fijan bases Docker por
digest y se amplía su comprobación en CI. El humo conserva el proveedor actual.
La sonda del edge valida la clave del gateway y la disponibilidad del modelo
local sin generar una respuesta en cada sondeo.

Al reindexar un corpus vacío se retiran las políticas antiguas. Antes de
retirarlas se copian a `ingesta_respaldos` dentro de la misma transacción.

## Resultado de la validación local

- `make test ARGS='-q'`: **227 passed, 1 xfailed**, 253,79 segundos.
- `make test-unit`: **28 pruebas pasadas** (23 del orquestador y 5 del panel).
- `bash scripts/bootstrap.sh`: **BOOTSTRAP OK**, incluido humo de chat, memoria,
  persistencia, CORS y límite de solicitudes, conservando el perfil local.
- Chromium visible: saludo único, rechazo de cita sin agenda, filtro de mañana
  a las 12 y ausencia de errores JavaScript/desbordamiento horizontal en ambos tamaños.
- Widget móvil: selección, confirmación, reserva, cambio y cancelación completos
  con la agenda aislada `citas_test`.
- Bases vacías: inicialización, migración, permisos de lectura sin escritura,
  conservación del catálogo y purga de datos sintéticos con respaldo comprobados.
- Corpus vacío: un fragmento retirado y su copia previa verificados.

Se retiraron los contenedores temporales y se detuvieron los servicios de pruebas.
Las bases y sus volúmenes se conservaron. El entorno principal queda levantado en
`http://localhost:8011/`, con panel en `http://localhost:9010/`.

## Cómo repetir las comprobaciones

```bash
make test-unit
make test ARGS='-q'
make test-widget
bash scripts/bootstrap.sh
make retencion ARGS=--simular
```

`orchestrator-test` hereda la implementación real y usa `appointments-test`, sin
publicar puertos. La regresión de reserva verifica selección, confirmación,
idempotencia, cambio y cancelación contra ese servicio.

Las evidencias adicionales están en `logs/arreglos-2026-10-06/`: arranque con
volúmenes vacíos, permisos de solo lectura, conservación de cambios del catálogo,
purga de datos sintéticos con respaldo, índice vacío y navegador real en
1440×900 y 390×844. El recorrido del widget de reserva se probó con un puente
local hacia el orquestador de pruebas; la agenda real no recibe esas reservas.

## Límites pendientes

- La agenda usa duración por día. Duraciones distintas por servicio siguen
  pendientes y tienen una prueba marcada `xfail`.
- La conversación está configurada para Volkswagen; el catálogo genérico por
  sí solo no convierte la conversación en un asistente para cualquier negocio.
- La retención debe programarse externamente. Las copias cifradas y los
  respaldos de políticas requieren su propia política de conservación.
- Esta evidencia es local. No demuestra despliegue en producción, ejecución
  remota de CI ni funcionamiento de proveedores de nube.
