#!/bin/sh
# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Spielt eine Sicherung von sicherung.sh zurück.
#   sh ruecksicherung.sh --probe <Ordner>         nur prüfen: in Hilfsdatenbanken einspielen und
#                                                 wieder verwerfen; der Betrieb läuft weiter
#   sh ruecksicherung.sh <Ordner>                 fragt vor dem Ersetzen nach
#   sh ruecksicherung.sh --ja-ersetzen <Ordner>   ohne Rückfrage (für Skripte)
#
# Eingespielt wird zuerst neben dem Bestand. Erst wenn beide Datenbanken vollständig da sind,
# stoppen Backend und Keycloak und die Datenbanken werden getauscht. Der bisherige Stand bleibt als
# mes_alt_… und keycloak_alt_… erhalten. Platzbedarf: noch einmal die Größe der Datenbanken.
set -eu
start=$(pwd)
cd "$(dirname "$0")"
docker() { command "${DOCKER:-docker}" "$@"; }
db() { docker compose exec -T db "$@"; }
# shellcheck disable=SC2016 # $POSTGRES_* gelten erst im Container
sql() { db sh -c 'psql -X -q -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$0" "$@"' "$@"; }

aufruf() {
  echo "Aufruf: sh ruecksicherung.sh [--probe | --ja-ersetzen] <Ordner der Sicherung>" >&2
  exit 2
}
fehler() {
  echo "FEHLER: $*" >&2
  exit 1
}

modus=fragen
case "${1:-}" in
  --probe) modus=probe; shift ;;
  --ja-ersetzen) modus=ersetzen; shift ;;
  -*) aufruf ;;
esac
[ $# -eq 1 ] || aufruf
ordner=$1
case "$ordner" in /* | [A-Za-z]:*) ;; *) ordner="$start/$ordner" ;; esac
[ -f "$ordner/SHA256SUMS" ] || fehler "$ordner ist keine Sicherung von sicherung.sh"

echo "Prüfsummen:"
(cd "$ordner" && sha256sum -c SHA256SUMS) || fehler "Die Sicherung ist beschädigt"
info() { sed -n "s/^$1=//p" "$ordner/info.txt"; }
ts_version=$(info timescaledb)
quelle=$(info datenbank)

# shellcheck disable=SC2016
mes_db=$(db sh -c 'printf %s "$POSTGRES_DB"')
[ "$quelle" = "$mes_db" ] ||
  fehler "Die Sicherung stammt aus der Datenbank $quelle, hier heißt sie $mes_db (POSTGRES_DB)"
# Die Erweiterung muss beim Einspielen dieselbe Version haben wie beim Sichern.
[ "$(sql postgres -v version="$ts_version" <<'EOSQL'
SELECT count(*) FROM pg_available_extension_versions
WHERE name = 'timescaledb' AND version = :'version';
EOSQL
)" = 1 ] || fehler "Das Datenbank-Image enthält TimescaleDB $ts_version nicht – mit dem Stand des MES zurückspielen, mit dem gesichert wurde"

if [ "$modus" = fragen ]; then
  echo
  echo "Sicherung:  $ordner (Migration $(info migration))"
  echo "Ersetzt werden die Datenbanken $mes_db und keycloak mit allem, was seither gebucht wurde."
  printf 'Zum Fortfahren RUECKSICHERUNG eingeben: '
  read -r antwort || antwort=
  [ "$antwort" = RUECKSICHERUNG ] || fehler "Abgebrochen, nichts geändert"
fi

stempel=$(date -u +%Y%m%d%H%M%S)
hilfs_mes="mes_neu_$stempel"
hilfs_kc="keycloak_neu_$stempel"

verwerfen() {
  for name in "$hilfs_mes" "$hilfs_kc"; do
    sql postgres -v name="$name" <<'EOSQL' || echo "Hilfsdatenbank $name bitte von Hand löschen" >&2
DROP DATABASE IF EXISTS :"name" WITH (FORCE);
EOSQL
  done
}
trap verwerfen EXIT
trap 'exit 1' HUP INT TERM

# --- 1. Neben dem Bestand einspielen

# Fehlende Rollen zuerst, weil die Datenbanken auf sie verweisen. Vorhandene bleiben.
sed -n 's/^CREATE ROLE .*;$/DO $$ BEGIN & EXCEPTION WHEN duplicate_object THEN NULL; END $$;/p' \
  "$ordner/rollen.sql" | sql postgres

einspielen() { # Datei, Hilfsdatenbank
  # shellcheck disable=SC2016
  db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$0"' "$2" <"$ordner/$1" ||
    fehler "$1 ließ sich nicht vollständig einspielen; der Bestand ist unverändert"
}

echo "Spiele $mes_db ein …"
sql postgres -v name="$hilfs_mes" -v version="$ts_version" <<'EOSQL'
SET client_min_messages = warning;
CREATE DATABASE :"name" TEMPLATE template0;
\connect :"name"
CREATE EXTENSION timescaledb VERSION :'version';
EOSQL
# Frische Sitzung; pre_restore setzt timescaledb.restoring an der Datenbank, also auch für
# pg_restore, und hält die Hintergrundprozesse an. post_restore macht beides rückgängig.
sql "$hilfs_mes" -c 'SELECT timescaledb_pre_restore()' >/dev/null
einspielen mes.dump "$hilfs_mes"
sql "$hilfs_mes" -c 'SELECT timescaledb_post_restore()' >/dev/null

echo "Spiele keycloak ein …"
sql postgres -v name="$hilfs_kc" <<'EOSQL'
CREATE DATABASE :"name" TEMPLATE template0;
EOSQL
einspielen keycloak.dump "$hilfs_kc"

migration=$(sql "$hilfs_mes" -c 'SELECT version_num FROM alembic_version')
[ "$migration" = "$(info migration)" ] || fehler "Unerwarteter Migrationsstand $migration"
echo "Eingespielt: Migration $migration, $(sql "$hilfs_mes" -c 'SELECT count(*) FROM job_order') Aufträge, $(sql "$hilfs_kc" -c 'SELECT count(*) FROM user_entity') Keycloak-Benutzer"

if [ "$modus" = probe ]; then
  echo "Probe bestanden: die Sicherung lässt sich zurückspielen. Am Bestand wurde nichts geändert."
  exit 0
fi

# --- 2. Tauschen

# Eigentümer, Zeitzone und Rechte der Datenbank selbst: pg_restore schreibt sie nur mit -C.
eigenschaften() { # Dump
  db pg_restore -C --schema-only -f - <"$ordner/$1" |
    grep -E '^(ALTER|GRANT|REVOKE) .*DATABASE '
}
eigenschaften_mes=$(eigenschaften mes.dump)
eigenschaften_kc=$(eigenschaften keycloak.dump)
echo "Stoppe Backend und Keycloak …"
docker compose stop backend keycloak

verbindungen() { # true | false: Verbindungen zu den vier Datenbanken erlauben
  sql postgres -v erlaubt="$1" -v mes="$mes_db" -v mes_neu="$hilfs_mes" -v kc_neu="$hilfs_kc" <<'EOSQL'
ALTER DATABASE :"mes" WITH ALLOW_CONNECTIONS :erlaubt;
ALTER DATABASE keycloak WITH ALLOW_CONNECTIONS :erlaubt;
ALTER DATABASE :"mes_neu" WITH ALLOW_CONNECTIONS :erlaubt;
ALTER DATABASE :"kc_neu" WITH ALLOW_CONNECTIONS :erlaubt;
EOSQL
}
# Umbenennen geht nur ohne Verbindungen (auch die der TimescaleDB-Prozesse). Eine Transaktion:
# entweder sind beide Datenbanken getauscht oder keine. Der alte Stand bleibt gesperrt.
tauschen() {
  verbindungen false &&
    {
      cat <<'EOSQL'
SELECT pg_terminate_backend(pid, 10000) FROM pg_stat_activity
WHERE datname IN (:'mes', 'keycloak', :'mes_neu', :'kc_neu');
BEGIN;
ALTER DATABASE :"mes" RENAME TO :"mes_alt";
ALTER DATABASE keycloak RENAME TO :"kc_alt";
ALTER DATABASE :"mes_neu" RENAME TO :"mes";
ALTER DATABASE :"kc_neu" RENAME TO keycloak;
EOSQL
      printf '%s\n' "$eigenschaften_mes" "$eigenschaften_kc"
      cat <<'EOSQL'
ALTER DATABASE :"mes" WITH ALLOW_CONNECTIONS true;
ALTER DATABASE keycloak WITH ALLOW_CONNECTIONS true;
COMMIT;
EOSQL
    } | sql postgres -v mes="$mes_db" -v mes_neu="$hilfs_mes" -v kc_neu="$hilfs_kc" \
      -v mes_alt="${mes_db}_alt_$stempel" -v kc_alt="keycloak_alt_$stempel" >/dev/null
}
if ! tauschen; then
  verbindungen true || true
  fehler "Der Tausch ist gescheitert, der Bestand ist unverändert. Backend und Keycloak sind gestoppt:
docker compose up -d --wait startet sie wieder."
fi
trap - EXIT

# Rollen samt Mitgliedschaften wie gesichert; für die vier Rollen des Stacks gilt die aktuelle .env.
{
  sed -e '/^CREATE ROLE /d' -e '/^\\/d' "$ordner/rollen.sql"
  cat <<'EOSQL'
\getenv benutzer POSTGRES_USER
\getenv passwort POSTGRES_PASSWORD
\getenv owner MES_OWNER_PASSWORD
\getenv app MES_APP_PASSWORD
\getenv kc KEYCLOAK_DB_PASSWORD
ALTER ROLE :"benutzer" PASSWORD :'passwort';
ALTER ROLE mes_owner PASSWORD :'owner';
ALTER ROLE mes_app PASSWORD :'app';
ALTER ROLE keycloak PASSWORD :'kc';
EOSQL
} | sql postgres

cat <<EOF

Zurückgespielt. Backend und Keycloak sind gestoppt. Jetzt mit denselben Compose-Dateien wie sonst
starten; dabei laufen fehlende Migrationen mit:
  docker compose up -d --wait

Der bisherige Stand liegt noch in ${mes_db}_alt_$stempel und keycloak_alt_$stempel.
Löschen, sobald alles geprüft ist (docs/betrieb.md).
EOF
