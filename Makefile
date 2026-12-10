# ShopForge developer commands. See README.md.
PY := .venv/bin/python

.PHONY: setup up test test-py test-web test-android e2e demo demo-m3 demo-m4 demo-m5 demo-m6-dryrun db

setup:            ## create the venv and install pinned deps
	uv venv -p 3.12 .venv
	uv pip install -p .venv -r requirements.lock
	uv pip install -p .venv --no-deps -e packages/contracts/python -e services/cad_worker -e services/api
	cd apps/web && npm ci && npx playwright --version

db:               ## start local Postgres 16 on :5433
	scripts/dev-db.sh start

up:               ## launch everything on http://127.0.0.1:8000
	scripts/up.sh

test: test-py test-web test-android   ## CI suite (no browser, no live stack needed beyond Postgres)

test-py: db
	$(PY) -m pytest -q packages/contracts/python/tests services/cad_worker/tests services/api/tests

test-web:
	cd apps/web && npx tsc -b && npx vitest run

test-android:     ## field app core (Kotlin/JVM); also builds the replay jar used by e2e and demo-m3
	cd apps/android && gradle -q :core:test :core:replayJar

e2e:              ## needs a fresh stack: SHOPFORGE_RESET=1 scripts/up.sh in another shell
	cd apps/web && npx playwright test

demo:             ## needs a fresh stack; writes docs/results/m1-acceptance.json
	$(PY) scripts/demo_m1.py

demo-m3:          ## needs a fresh stack and the replay jar; writes docs/results/m3-acceptance.json
	$(PY) scripts/demo_m3.py

demo-m6-dryrun:   ## needs a fresh stack and the replay jar; writes docs/results/m6-dryrun-report.{json,md}
	$(PY) scripts/demo_m6_dryrun.py

demo-m5:          ## needs a fresh stack and the replay jar; writes docs/results/m5-acceptance.json
	$(PY) scripts/demo_m5.py

demo-m4:          ## needs a fresh stack and the replay jar; writes docs/results/m4-acceptance.json
	$(PY) scripts/demo_m4.py
