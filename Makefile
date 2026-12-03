# Chatbot embebible — LiteLLM + Ollama — atajos de operacion
# Todos los objetivos usan el .env del repositorio.

SHELL := /bin/bash
COMPOSE := docker compose --env-file .env
COMPOSE_OLLAMA := docker compose --env-file .env -f docker-compose.yml -f docker-compose.ollama.yml --profile ollama-container

.DEFAULT_GOAL := help
.PHONY: help preflight up up-ollama down down-hard restart logs ps pull-models \
        switch-local switch-cloud smoke bootstrap backup restore \
        migrate chats chat errors trace logs-ui test test-fast test-security \
        test-db test-widget gateway-keys pin-images retencion restore-verificar \
        medir-herramientas gasto iconos gen-llm llm-cadenas llm-check \
        agencia-up agencia-down agencia-seed ingest-politicas giro panel \
        widget-build config clean

help: ## Muestra esta ayuda
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'

preflight: ## Verifica el entorno (Docker, puertos, Ollama)
	@bash scripts/preflight.sh

up: gen-llm ## Levanta el stack (Ollama nativo en el host)
	$(COMPOSE) up -d

up-ollama: gen-llm ## Levanta el stack con Ollama en contenedor
	$(COMPOSE_OLLAMA) up -d

down: ## Detiene el stack (conserva los volumenes)
	$(COMPOSE) down

down-hard: ## Detiene el stack y BORRA los volumenes (respalda antes)
	@bash scripts/respaldo-previo.sh "borrar TODOS los volúmenes (bases incluidas)"
	$(COMPOSE) down -v
	@echo "[down-hard] volúmenes borrados. El respaldo previo está en backups/."

restart: gen-llm ## Reinicia todos los servicios
	$(COMPOSE) restart

logs: ## Sigue los logs de todos los servicios
	$(COMPOSE) logs -f --tail=100

ps: ## Estado de los servicios
	$(COMPOSE) ps

config: ## Valida y muestra la configuracion resuelta de Compose
	$(COMPOSE) config

pull-models: ## Descarga los modelos en Ollama
	@bash scripts/pull-models.sh

gen-llm: ## Regenera la config de LiteLLM (cadenas de proveedores) desde providers.json + .env
	@python3 scripts/gen-llm-config.py

llm-cadenas: ## Muestra la cadena de proveedores de cada alias (sin tocar nada)
	@python3 scripts/gen-llm-config.py --listar

llm-check: ## Sondea cada proveedor de las cadenas, sin cache: ok/fallo, latencia, coste
	@bash scripts/llm-check.sh

switch-local: ## Cambia al escenario LOCAL (Ollama)
	@bash scripts/switch-profile.sh local

switch-cloud: ## Cambia al escenario NUBE
	@bash scripts/switch-profile.sh cloud

widget-build: ## Copia el widget de src/ a dist/
	@bash scripts/build-widget.sh

agencia-up: ## Levanta el bloque de la agencia (inventario, citas, politicas)
	@COMPOSE_PROFILES=$$(sed -n 's/^COMPOSE_PROFILES=//p' .env | head -1),agencia \
	 docker compose --env-file .env up -d --build agencia-db catalogo appointments policies admin
	@echo "Ahora: make agencia-seed"

agencia-down: ## Para el bloque de la agencia (el chat sigue vivo y degrada solo)
	@docker compose --env-file .env stop catalogo appointments policies

panel: ## Abre el panel de administracion en el navegador
	@port=$$(sed -n 's/^ADMIN_PORT=//p' .env | head -1 | tr -d ' '); \
	 user=$$(sed -n 's/^ADMIN_USER=//p' .env | head -1 | tr -d ' '); \
	 echo "http://localhost:$${port}/  ·  usuario: $${user}  ·  contraseña: en .env (ADMIN_PASSWORD)"; \
	 open "http://localhost:$${port}/" 2>/dev/null || true

agencia-seed: ## Carga esquema y datos de prueba de la agencia
	@bash scripts/agencia-seed.sh

ingest-politicas: ## Reindexa docs/politicas/ en el RAG (idempotente)
	@docker compose --env-file .env exec -T policies python -c \
	 "import urllib.request,json; print(json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8092/ingesta',method='POST'),timeout=300)))"

giro: ## Cambia el giro de ejemplo (agencia | clinica | restaurante): make giro ARGS=clinica
	@bash scripts/switch-giro.sh $(ARGS)

migrate: ## Aplica services/postgres/schema.sql a un stack ya levantado
	@bash scripts/migrate.sh

chats: ## Ultimas 20 conversaciones
	@bash scripts/console.sh chats

chat: ## Una conversacion completa:  make chat SID=<session_id>
	@bash scripts/console.sh chat "$(SID)"

errors: ## Ultimos 20 errores del chat
	@bash scripts/console.sh errors

trace: ## Traza de una peticion:  make trace RID=<request_id>
	@bash scripts/console.sh trace "$(RID)"

logs-ui: ## Abre Dozzle (visor de logs) en el navegador
	@echo "http://localhost:$$(sed -n 's/^DOZZLE_PORT=//p' .env | head -1 | tr -d ' ')/" && \
	 open "http://localhost:$$(sed -n 's/^DOZZLE_PORT=//p' .env | head -1 | tr -d ' ')/" 2>/dev/null || true

restore-verificar: ## Comprueba que el ultimo respaldo SE RESTAURA (base desechable)
	@bash scripts/restore.sh --verificar

retencion: ## Borra los datos que superan el plazo de .env (ARGS=--simular)
	@bash scripts/retencion.sh $(ARGS)

iconos: ## Regenera los PNG del logo desde el SVG (ARGS=--instalar los copia)
	@bash scripts/gen-iconos.sh $(ARGS)

gasto: ## Gasto por servicio contra su presupuesto (ARGS=--avisar sale con error)
	@bash scripts/gasto.sh $(ARGS)

medir-herramientas: ## Mide cuantas herramientas aguanta el modelo antes de fallar (C-d)
	@python3 scripts/medir-herramientas.py $(ARGS)

gateway-keys: ## Emite una clave virtual del gateway por servicio (S-b)
	@bash scripts/gateway-keys.sh $(ARGS)

pin-images: ## Informa de imagenes de terceros con version nueva (--aplicar para fijarla)
	@bash scripts/pin-images.sh $(ARGS)

test-db: ## Prepara la agenda de PRUEBAS (base y rol aparte de la real)
	@bash scripts/agencia-test-db.sh

# test-db va antes a proposito y es idempotente: initdb solo corre con el volumen
# vacio, asi que un stack ya levantado se quedaria sin la base de pruebas y las
# citas de prueba volverian a la agenda real. Ver PENDIENTE.md 1.3.
test: test-db ## Bateria completa de pruebas en contenedor (ARGS="-m security" para filtrar)
	@COMPOSE_PROFILES=$$(sed -n 's/^COMPOSE_PROFILES=//p' .env | head -1),test \
	 docker compose --env-file .env run --rm --build tester $(ARGS)

test-widget: ## Pruebas del widget en un navegador real (descarga ~2 GB la 1a vez)
	@COMPOSE_PROFILES=$$(sed -n 's/^COMPOSE_PROFILES=//p' .env | head -1),browser \
	 docker compose --env-file .env run --rm --build browser $(ARGS)

test-fast: ## Solo las pruebas que no invocan al modelo
	@$(MAKE) test ARGS='-m "not slow"'

test-security: ## Solo las regresiones de seguridad
	@$(MAKE) test ARGS="-m security"

smoke: ## Prueba de humo end-to-end
	@bash scripts/smoke-test.sh

bootstrap: ## Preflight + up + modelos + workflows + smoke, con reporte
	@bash scripts/bootstrap.sh

backup: ## Respalda las bases (chat y agencia)
	@bash scripts/backup.sh

restore: ## Restaura el ultimo respaldo (RESTORE_FILE=... para elegir)
	@bash scripts/restore.sh

clean: ## Borra los logs locales (NO toca backups/)
	rm -rf logs/*.txt logs/*.log
	@echo "[clean] logs borrados. backups/ no se toca: ver regla 11 de docs/PLAN.md."

.PHONY: test-scripts
test-scripts: ## Regresiones de los scripts (gateway de mentira y generador de cadenas; sin tocar el stack)
	@bash scripts/tests/gateway-keys.test.sh
	@python3 scripts/tests/test_gen_llm_config.py
	@python3 scripts/tests/test_giros_manifests.py

.PHONY: test-unit
test-unit: ## Guardas del servidor con gateway adversario (sin datos reales)
	docker compose --env-file .env run --rm --no-deps --build -v "$(CURDIR)/services/orchestrator/tests:/tests:ro" orchestrator python -m unittest discover -s /tests -v
	docker compose --env-file .env run --rm --no-deps --build -v "$(CURDIR)/services/admin/tests:/tests:ro" admin python -m unittest discover -s /tests -v
