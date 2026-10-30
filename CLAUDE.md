<!--
SPDX-FileCopyrightText: 2026 Tedex
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Arbeitsnotizen für Claude Code

Die Projektvorgaben (Stack, Datenmodell, MVP-Scope, Architekturregeln, Reihenfolge der
Schritte) liegen außerhalb des Repos; hier steht nur, was beim Arbeiten im Repo Zeit spart.
Architekturentscheidungen: `docs/adr/`.

## Arbeitsweise
- Direkt auf `main`, kleine Schritte; vor größeren Features Plan zeigen und auf Freigabe warten.
- Je Teilschritt: Tests grün → Conventional Commit → push → einmal `gh run watch`.
- Nicht committen: `docs/design-preview/`, `frontend/scripts/`. Keine Secrets, `deploy/.env`
  nie ausgeben (Demo-Passwort).
- Jede Quelldatei mit SPDX-Header (REUSE-Prüfung in der CI).

## Windows-Eigenheiten
- Smart App Control blockiert `.exe` aus venvs: `uv run python -m pytest`, `-m mypy`,
  Import-Linter über `uv run python -c "import sys; from importlinter.cli import
  lint_imports_command; sys.argv=['lint-imports']; lint_imports_command()"`.
- gh: `"/c/Program Files/GitHub CLI/gh.exe"`, docker:
  `"/c/Program Files/Docker/Docker/resources/bin/docker.exe"` (Docker Desktop ggf. starten).
- Längere Python-Skripte mit TSX-Inhalt nicht per Bash-Heredoc, sondern als Datei schreiben.
- Playwright-Pfade als Windows-Pfad (`C:/…`) übergeben, `/c/…` landet in `C:\c\…`.

## Prüfen (vor dem Commit)
Backend (im Ordner `backend`):
```
uv run ruff format . && uv run ruff check . && uv run python -m mypy app tests scripts migrations
uv run python -m pytest -m "not integration"      # schnell, ohne DB
sh scripts/itest.sh tests                          # alles gegen die Compose-DB
```
Nach API-Änderungen (CI prüft beides auf Aktualität):
```
uv run python -m scripts.export_openapi ../frontend/openapi.json
cd ../frontend && pnpm gen:api
```
Frontend (im Ordner `frontend`): `pnpm exec prettier --write src e2e`, `pnpm exec tsc -b --noEmit`,
`pnpm lint`, `pnpm exec vitest run`. Stack-E2E: `DEMO_PASSWORD=… pnpm e2e:stack --workers=1`
(lokal scheitern Tests, wenn Demo-Aufträge schon gestartet wurden; CI nutzt eine frische DB).

## Wo was liegt
- Domäne ohne Framework/DB (`backend/app/domain`, per Import-Linter erzwungen), Services in
  `app/services`, Router in `app/api` (Registrierung in `app/main.py`, Fehler → `app/api/errors.py`).
- Neue Spalten: Modell in `app/db/models.py` **und** Migration in `backend/migrations/versions`;
  `test_models_match_migrations` vergleicht auch Indizes.
- Mengen in der API als `Menge` (`app/api/common.py`, normalisiert Dezimalstellen).
- Plugins: öffentliche API `app/plugins/api.py`, Laden/Hooks in `registry.py`, `on_event` in
  `zustellung.py`, Beispiel `plugins/beispiele/pflichtkommentar.py` (im Stack aktiv, ADR 0002).
- Frontend-Typen: `src/api/types.ts` (Kurznamen auf `schema.ts`), Texte in `src/i18n/locales`.
- Demodaten: `scripts/demo_daten.py` (+ `demo_verlauf.py` für den OEE-Verlauf), im Stack
  `docker compose run --rm migrate python -m scripts.demo_daten` (im Ordner `deploy`).
