#!/bin/sh
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Zieht die TimescaleDB-Erweiterung in jeder Datenbank auf die Version des Images nach.
# Läuft vor den Migrationen; ohne neueres Image ändert sich nichts.
set -eu

for db in $(psql -X -At -c "SELECT datname FROM pg_database WHERE datallowconn AND NOT datistemplate"); do
  # Eigene Sitzung mit ALTER als erstem Befehl: vorher darf die alte Bibliothek nicht geladen
  # sein (auch eine Abfrage würde sie laden). Datenbanken ohne TimescaleDB überspringen.
  if ! ausgabe=$(psql -X -q -v ON_ERROR_STOP=1 -d "$db" -c "ALTER EXTENSION timescaledb UPDATE" 2>&1); then
    case "$ausgabe" in
      *"does not exist"*) continue ;;
      *) echo "$ausgabe" >&2; exit 1 ;;
    esac
  fi
  echo "TimescaleDB in ${db}: $(psql -X -At -d "$db" -c "SELECT extversion FROM pg_extension WHERE extname = 'timescaledb'")"
done
