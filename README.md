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
