#!/bin/bash
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Läuft einmalig beim ersten Start mit leerem Volume.
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set kc_password="$KEYCLOAK_DB_PASSWORD" <<-'EOSQL'
	CREATE EXTENSION IF NOT EXISTS timescaledb;
	ALTER DATABASE :"DBNAME" SET timezone TO 'UTC';
	CREATE ROLE keycloak LOGIN PASSWORD :'kc_password';
	CREATE DATABASE keycloak OWNER keycloak;
EOSQL
