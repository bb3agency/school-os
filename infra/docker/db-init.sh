#!/usr/bin/env bash
# Local/CI only: runs infra/db/bootstrap.sql once when the Postgres volume is first created, and
# again from `make db-bootstrap` (a container made before ADR-0080 has no SOS_DB_AUTH_PASSWORD).
# scripts/dev.py --keep-containers sends this script and the SQL itself (SOS_BOOTSTRAP_SQL=-, stdin).
set -euo pipefail
psql -v ON_ERROR_STOP=1 \
  -v app_password="${SOS_DB_APP_PASSWORD}" \
  -v migrator_password="${SOS_DB_MIGRATOR_PASSWORD}" \
  -v platform_password="${SOS_DB_PLATFORM_PASSWORD}" \
  -v readonly_password="${SOS_DB_READONLY_PASSWORD}" \
  -v auth_password="${SOS_DB_AUTH_PASSWORD:-dev-only-auth}" \
  --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}" \
  -f "${SOS_BOOTSTRAP_SQL:-/sos/bootstrap.sql}"
