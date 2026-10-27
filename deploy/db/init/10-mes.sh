#!/bin/bash
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Läuft einmalig beim ersten Start mit leerem Volume.
#
# Rollen:
#   mes_owner – besitzt das Schema, führt Migrationen aus (Dienst "migrate")
#   mes_app   – Backend; Rechte vergibt die Migration (u. a. change_log nur lesend)
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set owner_password="$MES_OWNER_PASSWORD" \
  --set app_password="$MES_APP_PASSWORD" \
  --set kc_password="$KEYCLOAK_DB_PASSWORD" <<-'EOSQL'
	CREATE EXTENSION IF NOT EXISTS timescaledb;
	ALTER DATABASE :"DBNAME" SET timezone TO 'UTC';

	CREATE ROLE mes_owner LOGIN PASSWORD :'owner_password';
	CREATE ROLE mes_app LOGIN PASSWORD :'app_password';
	ALTER DATABASE :"DBNAME" OWNER TO mes_owner;
	REVOKE ALL ON DATABASE :"DBNAME" FROM PUBLIC;
	GRANT CONNECT ON DATABASE :"DBNAME" TO mes_app;

	CREATE ROLE keycloak LOGIN PASSWORD :'kc_password';
	CREATE DATABASE keycloak OWNER keycloak;
EOSQL
