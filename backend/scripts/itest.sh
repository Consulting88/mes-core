#!/bin/sh
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Tests gegen die Datenbank des lokalen Compose-Stacks (Superuser aus deploy/.env).
# Aufruf im Ordner backend: sh scripts/itest.sh tests [pytest-Optionen]
set -e
cd "$(dirname "$0")/.."
URL=$(. ../deploy/.env; echo "postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@127.0.0.1:${DB_PORT:-5432}/postgres")
MES_TEST_DATABASE_URL="$URL" uv run python -m pytest "$@"
