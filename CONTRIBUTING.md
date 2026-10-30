# Mitwirken

Danke für dein Interesse an MES Core!

## Contributor License Agreement (CLA)

Beiträge von außen setzen die Zustimmung zur [CLA](CLA.md) voraus. Sie räumt Tedex die
Rechte ein, Beiträge neben der AGPL auch unter anderen Lizenzen zu verbreiten (Open Core).
Beim ersten Pull Request fragt der CLA-Assistent danach. Zugestimmt wird mit dem Kommentar
`Ich habe die CLA gelesen und stimme ihr zu.`, mit `recheck` prüft er erneut.

> **Hinweis:** Die CLA ist ein Entwurf und noch nicht juristisch geprüft. Bis dahin nehmen
> wir **keine externen Pull Requests** an.

## Werkzeuge

| Bereich  | Werkzeug                                 |
|----------|------------------------------------------|
| Python   | [uv](https://docs.astral.sh/uv/), Python 3.12 |
| Frontend | Node 22+, [pnpm](https://pnpm.io/) 9     |
| Stack    | Docker mit Compose v2                    |
| Hooks    | [pre-commit](https://pre-commit.com/)    |

```bash
uv tool install pre-commit
pre-commit install
```

## Lokal prüfen

```bash
# Backend (analog in edge/)
cd backend
uv sync
uv run ruff check . && uv run ruff format --check .
uv run mypy .
uv run lint-imports
uv run pytest

# Frontend
cd frontend
pnpm install
pnpm lint && pnpm format:check && pnpm typecheck
pnpm test
pnpm exec playwright install chromium
pnpm e2e
```

## Regeln

- **Commits** nach [Conventional Commits](https://www.conventionalcommits.org/de/): `feat:`, `fix:`, `test:`, `docs:`, `chore:`, `ci:`, `build:` …
- **SPDX-Header** in jeder Quelldatei:
  ```
  SPDX-FileCopyrightText: 2026 Tedex
  SPDX-License-Identifier: AGPL-3.0-or-later
  ```
  `reuse lint` prüft das in pre-commit und CI.
- **Domänenlogik** (`backend/app/domain`) importiert weder FastAPI noch SQLAlchemy – `lint-imports` erzwingt das.
- **Keine Secrets** im Repository. Konfiguration über Umgebungsvariablen (`MES_*`) und YAML.
- Alle Zeitstempel in UTC (`timestamptz`).
- UI-Texte nur über i18n (`frontend/src/i18n/locales`).
- Jede API: Pydantic-Schemas, OpenAPI-Doku, Tests für Happy Path und Fehlerfälle.
