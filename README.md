# MES Core

Open-Source-MES für den produzierenden Mittelstand: Auftrag, Charge und Maschinendaten in einem System.
Konfiguration statt Programmierung, deutsches UI, on-prem per Docker Compose.

Dieses Repository enthält den **Core** und den **Edge-Konnektor** unter
[AGPL-3.0-or-later](LICENSE). © 2026 Tedex.

## Schnellstart

Voraussetzung: Docker mit Compose v2.

```bash
cd deploy
cp .env.example .env   # Passwörter in .env anpassen!
docker compose up -d --build --wait
```

### Demo

Ein Befehl startet den Stack und legt Demo-Benutzer je Rolle (`demo-admin`, `demo-planer`,
`demo-werker`, `demo-qualitaet`, `demo-instandhaltung`, Passwort = `DEMO_PASSWORD` aus `.env`) sowie Demodaten an:
ein Werk mit Mischlinie (Simulator-Waage) und Montagelinie, Rezepturen, Chargen, Aufträge in
allen Status und ein Produktionsverlauf der letzten 7 Tage. Mehrfach aufrufbar.

```bash
sh demo.sh          # im Ordner deploy
sh demo.sh --neu    # Demo zurücksetzen: löscht ALLE Daten des Stacks
```

Was sich wo vorführen lässt: [docs/demo.md](docs/demo.md).

Produktiv werden Benutzer in Keycloak (Realm `mes`) angelegt und einer der Rollen
`admin`, `planer`, `werker`, `qualitaet`, `instandhaltung` zugeordnet.

Werke, Bereiche, Linien und Maschinen lassen sich per CSV anlegen:
[docs/anlagen-import.md](docs/anlagen-import.md).

| Dienst    | URL                              |
|-----------|----------------------------------|
| Frontend  | http://localhost:8080            |
| Backend   | http://localhost:8000/docs       |
| Keycloak  | http://localhost:8081            |
| MQTT      | `localhost:1883`                 |

Installation, Sicherung, Update und Überwachung: [docs/betrieb.md](docs/betrieb.md). Der Stack
läuft bisher nur über HTTP und ist so nicht für den Produktivbetrieb im Werksnetz gedacht.

## Aufbau

| Ordner      | Inhalt                                                     |
|-------------|------------------------------------------------------------|
| `backend/`  | FastAPI, SQLAlchemy (async), Domänenlogik (hexagonal)       |
| `edge/`     | Edge-Konnektor: Maschinen/Waagen → MQTT                     |
| `frontend/` | React-PWA: Werkerterminal, Stammdaten, OEE-Dashboard        |
| `deploy/`   | Docker Compose, DB-Init, Mosquitto-Konfiguration            |
| `docs/`     | Architekturentscheidungen (ADR) und Doku                    |

## Entwicklung

Siehe [CONTRIBUTING.md](CONTRIBUTING.md).
