#!/bin/sh
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Sichert die Datenbanken des MES und von Keycloak samt Rollen im laufenden Betrieb, liest die
# Sicherung zur Prüfung vollständig wieder ein und löscht danach alte Sicherungen.
# Aufruf (Einrichtung per cron: docs/betrieb.md):
#   sh sicherung.sh [Zielordner]     Standard: MES_SICHERUNG_ZIEL oder deploy/sicherungen
# MES_SICHERUNG_TAGE: Aufbewahrung in Tagen (Standard 14, 0 = nie löschen).
# Ein anderes docker-Programm über DOCKER=…
#
# Nicht enthalten: .env und Zertifikate – getrennt und verschlüsselt aufbewahren.
set -eu
start=$(pwd)
cd "$(dirname "$0")"
docker() { command "${DOCKER:-docker}" "$@"; }
db() { docker compose exec -T db "$@"; }

ziel=${1:-${MES_SICHERUNG_ZIEL:-$(pwd)/sicherungen}}
case "$ziel" in /* | [A-Za-z]:*) ;; *) ziel="$start/$ziel" ;; esac
tage=${MES_SICHERUNG_TAGE:-14}
case "$tage" in "" | *[!0-9]*) echo "MES_SICHERUNG_TAGE muss eine ganze Zahl sein" >&2; exit 2 ;; esac

# Die Dateien enthalten Passwort-Hashes und Personendaten: nur für den Aufrufer lesbar.
umask 077
mkdir -p "$ziel"
name="mes-$(date -u +%Y%m%d-%H%M%S)"
ordner="$ziel/.unvollstaendig-$name"
mkdir "$ordner"
trap 'rm -rf "$ordner"' EXIT
trap 'exit 1' HUP INT TERM

# Führt einen Befehl aus; dessen Meldungen landen im Protokoll und erscheinen nur bei Fehlern.
# (pg_dump warnt bei TimescaleDB immer wegen zirkulärer Fremdschlüssel im Katalog.)
schritt() {
  "$@" 2>>"$ordner/protokoll.txt" || {
    cat "$ordner/protokoll.txt" >&2
    echo "FEHLER: Sicherung abgebrochen, es wurde nichts gespeichert oder gelöscht" >&2
    exit 1
  }
}

# Anmeldung über den lokalen Socket im Container, daher ohne Passwort.
# shellcheck disable=SC2016 # $POSTGRES_* gelten erst im Container
{
  schritt db sh -c 'pg_dumpall -U "$POSTGRES_USER" --roles-only' >"$ordner/rollen.sql"
  schritt db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' >"$ordner/mes.dump"
  schritt db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc keycloak' >"$ordner/keycloak.dump"
  schritt db sh -c 'psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    >"$ordner/info.txt" <<'EOSQL'
SELECT 'datenbank=' || current_database();
SELECT 'postgresql=' || current_setting('server_version');
SELECT 'timescaledb=' || extversion FROM pg_extension WHERE extname = 'timescaledb';
SELECT 'migration=' || version_num FROM alembic_version;
EOSQL
}

# Prüfung: das Archiv ganz lesen und entpacken (nicht nur das Inhaltsverzeichnis).
for datei in mes keycloak; do
  schritt db pg_restore -f /dev/null <"$ordner/$datei.dump"
done
schritt db pg_restore --list <"$ordner/mes.dump" >"$ordner/inhalt.txt"
if ! grep -q 'TABLE DATA public alembic_version' "$ordner/inhalt.txt" ||
  ! grep -q '^timescaledb=' "$ordner/info.txt" || ! grep -q '^CREATE ROLE' "$ordner/rollen.sql"; then
  echo "FEHLER: Die Sicherung ist unvollständig und wurde verworfen" >&2
  exit 1
fi
rm "$ordner/inhalt.txt"
(cd "$ordner" && sha256sum mes.dump keycloak.dump rollen.sql info.txt >SHA256SUMS)

mv "$ordner" "$ziel/$name"
trap - EXIT
echo "Sicherung geprüft: $ziel/$name ($(du -sh "$ziel/$name" | cut -f1))"

# Erst nach einer gelungenen Sicherung aufräumen, und nur Ordner mit dem eigenen Namensmuster.
if [ "$tage" -gt 0 ]; then
  find "$ziel" -mindepth 1 -maxdepth 1 -type d ! -name "$name" \
    -name 'mes-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]' \
    -mtime "+$tage" -print -exec rm -rf {} + | sed 's/^/Gelöscht (älter als die Aufbewahrung): /'
fi
