#!/bin/sh
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Demo vorbereiten: Stack bauen und starten, Demo-Benutzer und Demodaten anlegen (idempotent).
# Aufruf im Ordner deploy:
#   sh demo.sh         bestehende Daten bleiben erhalten
#   sh demo.sh --neu   Demo zurücksetzen – löscht ALLE Daten des Stacks (Volumes)
# Ein anderes docker-Programm über DOCKER=…, z. B. unter Windows ohne docker im PATH.
set -e
cd "$(dirname "$0")"
docker() { command "${DOCKER:-docker}" "$@"; }

case "${1:-}" in
  "") ;;
  --neu) docker compose --profile demo down -v ;;
  *) echo "Aufruf: sh demo.sh [--neu]" >&2; exit 2 ;;
esac
docker compose up -d --build --wait --wait-timeout 300
docker compose --profile demo run --rm keycloak-demo-users
docker compose run --rm migrate python -m scripts.demo_daten
echo "Demo bereit: http://localhost:8080 (Benutzer demo-<rolle>, Passwort DEMO_PASSWORD aus .env)"
