# ADR 0001 – Verbindlicher Tech-Stack

- **Status:** angenommen
- **Datum:** 2026-10-27

## Kontext

Das MES soll on-prem in unter einer Stunde installierbar sein, von einem kleinen Team gepflegt werden
und später ein proprietäres Compliance-Modul (Audit Trail, E-Signatur, eBR) aufnehmen können,
ohne dass Core-Code geändert werden muss.

## Entscheidung

| Bereich      | Wahl                                                                 |
|--------------|----------------------------------------------------------------------|
| Backend      | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2      |
| Datenbank    | PostgreSQL 16 + TimescaleDB (TagValue als Hypertable)                 |
| Messaging    | MQTT (Mosquitto), Client aiomqtt                                      |
| Edge         | eigener Python-Dienst: asyncua, pymodbus, pyserial-asyncio            |
| Frontend     | React 18, TypeScript, Vite, PWA, TanStack Query, Tailwind, i18next    |
| Auth         | Keycloak (OIDC); Rollen admin, planer, werker, qualitaet              |
| Tests        | pytest, pytest-asyncio, httpx; Vitest, Playwright                     |
| Qualität     | ruff, mypy (strict), import-linter, eslint, prettier, REUSE, pre-commit |
| Paketierung  | uv (Python), pnpm (Frontend)                                          |
| Deployment   | Docker Compose: db, mqtt, keycloak, backend, edge, frontend           |

## Konsequenzen

- Hexagonale Architektur: `app.domain` ist frei von Framework- und DB-Importen; import-linter prüft das in der CI.
- Core (AGPL-3.0-or-later) und Compliance-Modul (proprietär) liegen in getrennten Repositories.
  Der Core stellt dafür Plugin-Hooks, Event-Bus und ein append-only Änderungslog bereit.
