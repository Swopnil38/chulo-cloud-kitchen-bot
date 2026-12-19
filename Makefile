PY ?= python3
VENV ?= .venv
BIN := $(VENV)/bin

.PHONY: install dev test lint seed chat

install:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -U pip
	$(BIN)/pip install -e ".[dev]"

dev:
	$(BIN)/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1

test:
	$(BIN)/pytest -q

lint:
	$(BIN)/ruff check .

seed:
	$(BIN)/python -m scripts.seed

chat:
	$(BIN)/python -m scripts.chat_cli --no-llm
