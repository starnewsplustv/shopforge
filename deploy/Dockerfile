# One image for the API and the CAD worker (different commands, separate containers).
FROM node:22-bookworm-slim AS web
WORKDIR /src
COPY apps/web/package.json apps/web/package-lock.json apps/web/
RUN cd apps/web && npm ci --ignore-scripts
COPY packages/contracts/schemas packages/contracts/schemas
COPY fixtures/contracts fixtures/contracts
COPY apps/web apps/web
RUN cd apps/web && npm run build

FROM python:3.12-slim-bookworm
# OCP (OpenCascade wheels) links libGL even without a display.
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY packages packages
COPY services services
COPY fixtures fixtures
RUN pip install --no-cache-dir --no-deps -e packages/contracts/python -e services/cad_worker -e services/api
COPY --from=web /src/apps/web/dist apps/web/dist
ENV SHOPFORGE_OBJECT_ROOT=/data/objects PYTHONUNBUFFERED=1
RUN useradd -r -u 10001 shopforge && mkdir -p /data/objects && chown -R shopforge /data
USER shopforge
