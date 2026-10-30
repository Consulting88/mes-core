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

Zum Ausprobieren mit Demo-Benutzern je Rolle (`demo-admin`, `demo-planer`, `demo-werker`,
`demo-qualitaet`, Passwort = `DEMO_PASSWORD` aus `.env`):

```bash
docker compose up -d --build --wait
docker compose --profile demo run --rm keycloak-demo-users
```

Demodaten (Werk mit Misch- und Montagelinie, Materialien, Rezepturen, Aufträge und ein
Produktionsverlauf der letzten 7 Tage für das OEE-Dashboard) anlegen:

```bash
docker compose run --rm migrate python -m scripts.demo_daten
```

Produktiv werden Benutzer in Keycloak (Realm `mes`) angelegt und einer der Rollen
`admin`, `planer`, `werker`, `qualitaet` zugeordnet.

| Dienst    | URL                              |
|-----------|----------------------------------|
| Frontend  | http://localhost:8080            |
| Backend   | http://localhost:8000/docs       |
| Keycloak  | http://localhost:8081            |
| MQTT      | `localhost:1883`                 |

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
