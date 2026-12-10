# ShopForge developer commands. See README.md.
PY := .venv/bin/python

.PHONY: setup up test test-py test-web e2e demo db

setup:            ## create the venv and install pinned deps
	uv venv -p 3.12 .venv
	uv pip install -p .venv -r requirements.lock
	uv pip install -p .venv --no-deps -e packages/contracts/python -e services/cad_worker -e services/api
	cd apps/web && npm ci && npx playwright --version

db:               ## start local Postgres 16 on :5433
	scripts/dev-db.sh start

up:               ## launch everything on http://127.0.0.1:8000
	scripts/up.sh

test: test-py test-web   ## CI suite (no browser, no live stack needed beyond Postgres)

test-py: db
	$(PY) -m pytest -q packages/contracts/python/tests services/cad_worker/tests services/api/tests

test-web:
	cd apps/web && npx tsc -b && npx vitest run

e2e:              ## needs a fresh stack: SHOPFORGE_RESET=1 scripts/up.sh in another shell
	cd apps/web && npx playwright test

demo:             ## needs a fresh stack; writes docs/results/m1-acceptance.json
	$(PY) scripts/demo_m1.py
