.PHONY: init serve dev-web build-web test

PYTHON := backend/.venv/bin/python
OPENPIPE := backend/.venv/bin/openpipe
PYTEST := backend/.venv/bin/pytest

init:
	$(OPENPIPE) init

serve:
	$(OPENPIPE) serve --host 127.0.0.1 --port 8420

dev-web:
	cd web && npm run dev

build-web:
	cd web && npm run build

test:
	cd backend && .venv/bin/pytest -v
