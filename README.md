# ShopForge (Lawless Shopform)

Private fabrication workspace for Lawless Welding & Fabrications. A field tech captures a machine and its critical dimensions, the shop edits a real CAD model in the browser against locked dimensions, and releases a revisioned shop packet that the field crew can align in AR.

**Status: milestones 1 (plate browser-to-cut slice), 2 (formed pan, review, released shop packet) 3 (field capture with offline sync, browser evidence panel) 4 (AR alignment math, gate and check log; marker sightings simulated) 5 (typed command editing with an offline parser and an optional Claude provider), plus milestone 6 pilot prep (authorization gate, pilot report, synthetic dry run) on synthetic data. The Lawless pilot itself has not run (see `docs/pilot.md`).** The Android app shell is not compiled yet (no Android SDK in the build sandbox); its capture and sync core is built and tested on the JVM. All jobs here are synthetic; synthetic releases are marked as such and stay in demo jobs.

## Launch

Requirements: Linux or macOS shop server, Python 3.12, Node 22, `uv`, PostgreSQL 16 binaries (for the local dev database), Chrome (browser test only).

```bash
make setup                     # venv + pinned Python deps (requirements.lock) + npm ci
SHOPFORGE_RESET=1 scripts/up.sh   # Postgres on :5433, migrations, seed, CAD worker, API + web on :8000
```

Open the URL it prints (`http://127.0.0.1:8000/?job=<id>`). Dev tokens are picked from the user menu: `dev-fabricator` (view, draft), `dev-shop-lead` (all roles), `dev-tech` (view, capture), `dev-outsider` (not a member).

Docker Compose for the pilot server: `docker compose -f deploy/docker-compose.yml up --build` (Postgres, migrate+seed, API, CAD worker, Caddy HTTPS on :8443). See the note in `docs/results/M1-RESULTS.md`: the image build was not completed in the build sandbox.

## Tests

| Command | What | Needs |
|---|---|---|
| `make test-py` | contracts, units, geometry, exports, independent STEP/DXF readers, coordinate conversion, bounded worker, API, access control, immutability | local Postgres (`make db`) |
| `make test-web` | TypeScript typecheck, golden unit/operation fixtures through the TS decoders | Node |
| `make e2e` | real browser: select a hole, numeric edit, apply, reload, download STEP+DXF, verify them independently, 270 mm rejection, inch entry, edit conflict | fresh stack (`SHOPFORGE_RESET=1 scripts/up.sh`) and Chrome |
| `make demo` | milestone 1 acceptance demo over HTTP, writes `docs/results/m1-acceptance.json` | fresh stack |
| `make test-android` | Kotlin field core tests; builds the replay jar used by the capture e2e and demo | JDK 21 + Gradle |
| `make demo-m6-dryrun` | milestone 6 dry run on synthetic data: gate, capture, release, cut-import check, second-tech AR, fit, pilot report | fresh stack + replay jar |
| `make demo-m5` | milestone 5: replayed shop commands, stale previews, injected note, release request | fresh stack + replay jar |
| `make demo-m4` | milestone 4: marker, AR package, alignment gate with simulated sightings, simulated benchmark | fresh stack + replay jar |
| `make demo-m3` | milestone 3 acceptance: offline capture, force quit, crash mid-upload, sync once | fresh stack + replay jar |
| `.venv/bin/python scripts/demo_m2.py` | milestone 2 acceptance demo (pan, review, failed export, release, recipe change) | fresh stack with `SHOPFORGE_ALLOW_FAULT_INJECTION=1` |

`tools/verify_exports.py` checks a STEP and a DXF with the standard library only (no build123d, OpenCascade or ezdxf).

## Layout

```
apps/web/              React + TypeScript + Vite + Three.js workshop
apps/ios/              (empty) field app; Android-first now, see docs/decisions.md
services/api/          FastAPI, SQL migrations, auth, seed
services/cad_worker/   build123d/OpenCascade rebuilds in bounded child processes, Postgres queue consumer
packages/contracts/    JSON Schemas (part definition, operations, preview request) + Python helpers
fixtures/conveyor/     synthetic 300x140x3 plate, source measurements
fixtures/contracts/    golden unit and operation cases shared by every decoder
deploy/                Dockerfile, docker-compose.yml
tools/                 independent export verifier
docs/                  decisions, conventions, operations guide, demo script, results, open hardware checks
```

## Docs

- [docs/demo-m1.md](docs/demo-m1.md): acceptance demo steps and expected outputs
- [docs/results/M1-RESULTS.md](docs/results/M1-RESULTS.md), [M2-RESULTS.md](docs/results/M2-RESULTS.md), [M3-RESULTS.md](docs/results/M3-RESULTS.md), [M4-RESULTS.md](docs/results/M4-RESULTS.md), [ar-benchmark.md](docs/ar-benchmark.md): measured results and which checks ran
- [docs/conventions.md](docs/conventions.md): units, frames, platform conversions
- [docs/decisions.md](docs/decisions.md): decisions and deviations from the brief
- [docs/operations.md](docs/operations.md): workers, backup/restore, replaying failed builds, prompt provider switch
- [docs/migrations.md](docs/migrations.md): schema migrations
- [docs/hardware-checks.md](docs/hardware-checks.md): device checks still open
