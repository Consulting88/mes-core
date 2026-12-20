<!--
SPDX-FileCopyrightText: 2026 Tedex
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Betrieb

Alle Befehle laufen im Ordner `deploy` auf dem Server. Wer weitere Compose-Dateien einbindet, trägt
sie einmal in der `.env` ein, dann gelten sie für jeden Befehl:
`COMPOSE_FILE=docker-compose.yml:weitere-datei.yml` (unter Windows mit `;` getrennt).

## Stand der Absicherung

**Der Stack liefert Oberfläche, API und Anmeldung bisher nur über HTTP aus**, eine Ergänzung für
HTTPS fehlt noch. Das hat Folgen, sobald andere Rechner als der Server selbst zugreifen:

- Passwörter und Tokens gehen im Klartext durch das Netz.
- Browser sperren die Anmeldung (PKCE braucht WebCrypto), den Service Worker und die Installation
  als App außerhalb von `localhost`, solange die Seite nicht über HTTPS kommt.
- Keycloak läuft im Entwicklungsmodus (`start-dev`).

Bis dahin eignet sich der Stack für Schnellstart, Demo und Entwicklung auf einem Rechner, nicht für
den Produktivbetrieb im Werksnetz.

## Voraussetzungen

- Server mit Docker und Compose v2, `git`, für die Sicherung `sha256sum` und `find`.
- Größenordnung: Es gibt noch keine Lastmessung. Maßgeblich für den Plattenplatz sind die Messwerte
  (Zahl der Tags mal Abtastrate). Sie werden nach 7 Tagen komprimiert und nach
  `MES_TAGWERTE_AUFBEWAHRUNG_TAGE` (Standard 365) gelöscht. Den Verbrauch nach den ersten Wochen
  ablesen und hochrechnen:

  ```bash
  docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT pg_size_pretty(pg_database_size(current_database()))"'
  ```

- Die Rücksicherung braucht vorübergehend noch einmal so viel Platz wie beide Datenbanken.
- Docker begrenzt seine Logs von sich aus nicht. In `/etc/docker/daemon.json` eine Grenze setzen,
  etwa `{"log-driver": "json-file", "log-opts": {"max-size": "50m", "max-file": "5"}}`, Docker neu
  starten und die Container neu anlegen.

## Installation

1. Einen veröffentlichten Stand auschecken: `git clone …`, dann `git checkout v<Version>`.
2. `cp .env.example .env && chmod 600 .env` und **jedes** `bitte-aendern` ersetzen, z. B. mit
   `openssl rand -hex 24`. Danach darf `grep bitte-aendern .env` nichts mehr finden.
3. `docker compose up -d --build --wait`
4. Prüfen: `curl -fsS http://localhost:8000/health/ready`
5. Benutzer anlegen, Sicherung einrichten (beides unten).

Die Adressen `MES_PUBLIC_URL`, `MES_API_URL` und `MES_KEYCLOAK_URL` vor dem ersten Start festlegen.
Der Realm wird nur dann importiert; spätere Änderungen gehören zusätzlich in Keycloak: Realm `mes`,
Client `mes-frontend`, Felder „Valid redirect URIs“, „Valid post logout redirect URIs“ und „Web
origins“.

## Benutzer und Rollen

Benutzer legt Keycloak an: Adminkonsole unter `MES_KEYCLOAK_URL`, Realm `mes` (nicht `master`),
„Users“. Passwörter brauchen mindestens 12 Zeichen. Unter „Role mapping“ eine Rolle zuordnen:

| Rolle | Darf |
|---|---|
| `werker` | Aufträge ausführen, Prüfungen erfassen, Abweichungen und Störungen melden |
| `planer` | Stammdaten, Aufträge planen und importieren, ERP-Rückmeldungen |
| `qualitaet` | Rezepturen und Chargen freigeben, Prüfpläne, Abweichungen, Änderungslog |
| `instandhaltung` | Wartungspläne, Wartungen, Störmeldungen bearbeiten |
| `admin` | alles |

`erp_import` ist für die ERP-Schnittstelle gedacht, nicht für Personen. Scheidet jemand aus, den
Benutzer deaktivieren statt löschen.

## Sicherung

```bash
sh sicherung.sh /mnt/sicherung/mes
```

Das Skript sichert im laufenden Betrieb die Datenbanken `mes` und `keycloak` samt Rollen, liest die
Dateien zur Prüfung vollständig wieder ein und löscht erst danach Sicherungen, die älter sind als
`MES_SICHERUNG_TAGE` (Standard 14, `0` = nie). Bei einem Fehler endet es mit einem Code ungleich 0
und lässt ältere Sicherungen unberührt. Täglich per cron, als Benutzer mit Zugriff auf Docker:

```cron
15 2 * * * MES_SICHERUNG_TAGE=30 sh /opt/mes-core/deploy/sicherung.sh /mnt/sicherung/mes
```

- Das Ziel gehört auf einen anderen Rechner oder Datenträger. Es enthält Personendaten und
  Passwort-Hashes, der Zugriff ist entsprechend zu beschränken.
- **Getrennt sichern**, weil es nicht enthalten ist: die `.env` (am besten im Passwortspeicher der
  IT) und eigene Dateien wie das Tag-Mapping des Edge-Konnektors. Ohne `.env` lässt sich der Stack
  nur mit neuen Passwörtern aufsetzen.
- Nicht gesichert werden die Puffer von MQTT und Edge (Werte, die noch nicht im MES sind).

Einmal im Quartal und vor jedem Update die Sicherung erproben. Das läuft neben dem Betrieb und
ändert den Bestand nicht:

```bash
sh ruecksicherung.sh --probe /mnt/sicherung/mes/mes-<Datum>-<Uhrzeit>
```

## Wiederherstellung

```bash
sh ruecksicherung.sh /mnt/sicherung/mes/mes-<Datum>-<Uhrzeit>
docker compose up -d --wait
```

Das Skript fragt vor dem Ersetzen nach. Es spielt erst alles in Hilfsdatenbanken ein, stoppt dann
Backend und Keycloak und tauscht beide Datenbanken in einem Schritt. Scheitert etwas vorher, bleibt
der Bestand unverändert. Alle Buchungen seit der Sicherung fehlen danach. Der bisherige Stand bleibt
als `mes_alt_…` und `keycloak_alt_…` erhalten; wenn alles stimmt, löschen:

```bash
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "\l *_alt_*"'
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE mes_alt_<Nummer>"'
```

**Neuer Server:** denselben Stand des MES auschecken wie bei der Sicherung, die gesicherte `.env`
hineinlegen, dann

```bash
docker compose up -d --wait db
sh ruecksicherung.sh <Ordner der Sicherung>
docker compose up -d --build --wait
```

Für die Rollen des Stacks gelten die Passwörter der aktuellen `.env`, nicht die aus der Sicherung.

## Update

1. Im `CHANGELOG.md` den Abschnitt der neuen Version lesen.
2. `sh sicherung.sh <Ziel>` und `sh ruecksicherung.sh --probe <Sicherung>`.
3. `git fetch --tags && git checkout v<neu>`, `.env.example` auf neue Einträge durchsehen.
4. `docker compose up -d --build --wait` – Migrationen laufen dabei mit.
5. Anmelden, einen Auftrag am Terminal öffnen, `/health/ready` prüfen.

**Rückweg:** Der alte Stand des MES läuft nicht mit der migrierten Datenbank, es braucht die Sicherung
aus Schritt 2; Buchungen seither gehen verloren. Ältere Images können außerdem eine neuere
TimescaleDB nicht öffnen. Deshalb mit leerer Datenbank beginnen. **Der zweite Befehl löscht die
Datenbank endgültig**, also nur nach bestandener Probe:

```bash
docker compose down
docker volume rm mes_db-data
git checkout v<alt>
docker compose up -d --wait db
sh ruecksicherung.sh <Sicherung aus Schritt 2>
docker compose up -d --build --wait
```

## Überwachung

| Was | Wie | Alarm, wenn |
|---|---|---|
| Backend, Datenbank, MQTT | `http://<server>:8000/health/ready` | nicht HTTP 200 |
| Container | `docker compose ps` | nicht `healthy` (`migrate` und `db-update` sind nach dem Start beendet) |
| Sicherung | Alter des neuesten Ordners `mes-…` im Ziel | älter als ein Tag |
| Plattenplatz | `df -h` | unter 20 % frei |
| ERP-Rückmeldungen | Oberfläche „ERP-Rückmeldungen“, Filter „Aufgegeben“ | nicht leer |
| Plugins | Oberfläche „Plugins“ (Admin): Rückstand, Versuche, letzter Fehler | Rückstand wächst |

`/health/…` nur am Port des Backends abfragen: Port 8080 beantwortet jeden unbekannten Pfad mit der
Startseite und HTTP 200.

Rückstände für ein Überwachungssystem:

```bash
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'EOSQL'
SELECT status, count(*), min(angelegt_am) AS aeltester
FROM erp_rueckmeldung WHERE status <> 'gesendet' GROUP BY status;
SELECT name, (SELECT coalesce(max(nr), 0) FROM event) - nr AS rueckstand, versuche, letzter_fehler
FROM plugin_cursor;
SELECT (SELECT coalesce(max(nr), 0) FROM event) - nr AS events_ohne_mqtt FROM mqtt_cursor;
SELECT edge_id, status, now() - empfangen_am AS alter, puffer FROM edge_status;
EOSQL
```

Mit `MES_ERP_ADAPTER=keiner` bleiben Rückmeldungen immer `offen`.

Logs: `docker compose logs -f --since 1h backend` (ebenso `keycloak`, `mqtt`, `edge`, `db`). Mehr
Einzelheiten mit `LOG_LEVEL=DEBUG` in der `.env` und `docker compose up -d`.

## Fehlerbehebung

| Beobachtung | Ursache und Abhilfe |
|---|---|
| Anmeldung scheitert im Browser mit „Crypto.subtle is available only in secure contexts“ | Zugriff über HTTP von einem anderen Rechner, siehe „Stand der Absicherung“ |
| Keycloak: „Invalid parameter: redirect_uri“ | `MES_PUBLIC_URL` nach dem ersten Start geändert: Adressen im Client `mes-frontend` nachziehen |
| API antwortet 401 trotz Anmeldung | `MES_KEYCLOAK_URL` passt nicht zum Token oder die Uhr des Servers geht falsch (30 s Toleranz) |
| `up` bleibt bei `migrate` stehen | `docker compose logs db-update migrate` |
| Passwort in der `.env` geändert, Dienst kommt nicht mehr in die Datenbank | Die Init-Skripte laufen nur beim ersten Start: Passwort der Rolle in PostgreSQL ebenfalls ändern |
| Rücksicherung: „enthält TimescaleDB … nicht“ | mit dem Stand des MES zurückspielen, mit dem gesichert wurde |
| Rücksicherung: „Der Tausch ist gescheitert“ | Der Bestand ist unverändert; Meldung darüber beheben, `docker compose up -d --wait` |

Weitere Themen: [MQTT](mqtt.md), [SAP](erp-sap.md).

## Absichern

- Ports: 8080 (Oberfläche), 8000 (API), 8081 (Keycloak) und 1883 (MQTT) hören auf allen
  Schnittstellen, 5432 (Datenbank) nur auf dem Server. Von Docker veröffentlichte Ports umgehen
  Firewalls wie `ufw`: Regeln in der Kette `DOCKER-USER` oder in der Firewall davor setzen.
- Keycloak-Verwaltung: In Keycloak im Realm `master` ein persönliches Administratorkonto mit
  zweitem Faktor anlegen und das Startkonto aus der `.env` danach löschen. `KEYCLOAK_ADMIN` und
  `KEYCLOAK_ADMIN_PASSWORD` bleiben in der `.env` nötig, wirken dann aber nicht mehr.
- Demo-Benutzer (`demo-…`) gehören nicht auf ein Produktivsystem.
- `.env` und Sicherungen nur für die IT lesbar halten.
- Docker, das Betriebssystem und das MES aktuell halten.
