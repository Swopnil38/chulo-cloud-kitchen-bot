# Chulo: common commands (macOS / Linux). Windows: see scripts/setup.ps1 and scripts/run.ps1.
PY ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
PORT ?= 8000
TUNNEL_CONFIG ?= deploy/cloudflared/config.yml
IMAGE ?= chulo
NODE ?= node
NPM ?= npm
BRIDGE_DIR := bridge/whatsapp-web

.DEFAULT_GOAL := help
.PHONY: help setup install dev run test lint fmt check-docs seed chat print-test doctor \
	tunnel-dev tunnel backup purge reset-db autostart-install autostart-uninstall \
	docker-build docker-run docker-up docker-down bridge bridge-install bridge-qr bridge-test

help: ## Show this list
	@grep -hE '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*## "}; {printf "  make %-20s %s\n", $$1, $$2}'

setup: ## First-time setup: venv, packages, .env, demo data, doctor
	VENV=$(VENV) PYTHON=$(PY) scripts/setup.sh

install: ## Create the venv and install packages (with test tools)
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -U pip
	$(BIN)/pip install -e ".[dev]"

dev: ## Run the app with auto-reload (development)
	$(BIN)/python -m scripts.serve --reload

run: ## Run the app (production style, one worker)
	$(BIN)/python -m scripts.serve

test: ## Run the test suite
	$(BIN)/pytest -q

lint: ## Lint with ruff
	$(BIN)/ruff check .

fmt: ## Auto-fix lint issues (imports, upgrades)
	$(BIN)/ruff check --fix .

check-docs: ## Check that relative links in the Markdown docs work
	$(BIN)/python -m scripts.check_docs

seed: ## Load demo orders into the database
	$(BIN)/python -m scripts.seed

chat: ## Chat with the bot in the terminal (no Meta, no AI model)
	$(BIN)/python -m scripts.chat_cli --no-llm

print-test: ## Print a sample kitchen ticket with the configured printer
	$(BIN)/python -m scripts.test_print

doctor: ## Check configuration, database, printer, AI model, Meta tokens, tunnel
	$(BIN)/python -m scripts.doctor

tunnel-dev: ## Quick test tunnel (random trycloudflare.com URL, changes every run)
	cloudflared tunnel --url http://127.0.0.1:$(PORT)

tunnel: ## Run the named Cloudflare tunnel in the foreground
	cloudflared tunnel --no-autoupdate --config $(TUNNEL_CONFIG) run

backup: ## Back up the database and Excel files into backups/
	$(BIN)/python -m scripts.backup

purge: ## Anonymise customer details older than 180 days
	$(BIN)/python -m scripts.purge_old --days 180

reset-db: ## Empty the database (backup first); stop the bot before running
	$(BIN)/python -m scripts.reset_db

autostart-install: ## Start the app and tunnel automatically at login (macOS) / boot (Linux)
	$(BIN)/python -m scripts.autostart install

autostart-uninstall: ## Remove the auto-start services
	$(BIN)/python -m scripts.autostart uninstall

bridge-install: ## Install the WhatsApp web bridge packages (needs Node.js 20+)
	@$(NODE) -e 'process.exit(+process.versions.node.split(".")[0] >= 20 ? 0 : 1)' || \
		{ echo "Node.js 20 or newer is needed: see docs/WHATSAPP_WEB_BRIDGE.md"; exit 1; }
	cd $(BRIDGE_DIR) && $(NPM) ci --omit=dev --no-audit --no-fund

bridge: ## Run the WhatsApp web bridge (unofficial; WHATSAPP_PROVIDER=web_bridge)
	$(NODE) $(BRIDGE_DIR)/index.js

bridge-qr: ## Show the address of the QR page used to link the WhatsApp number
	@$(BIN)/python -c 'from app.config import get_settings; s = get_settings(); \
		print(f"Open {s.bridge_url.rstrip(chr(47))}/qr in a browser on this computer, then scan it in WhatsApp > Linked devices")'

bridge-test: ## Run the bridge's own tests (node --test)
	cd $(BRIDGE_DIR) && $(NODE) --test

docker-build: ## Build the Docker image (Linux servers, network printers only)
	docker build -t $(IMAGE) .

docker-run: ## Run the image alone (Ollama on the host)
	docker run --rm -it -p 127.0.0.1:$(PORT):8000 --env-file .env -e APP_HOST=0.0.0.0 \
		-v "$(CURDIR)/data:/app/data" $(IMAGE)

docker-up: ## Start app + Ollama with docker compose
	docker compose up -d --build

docker-down: ## Stop docker compose
	docker compose down
