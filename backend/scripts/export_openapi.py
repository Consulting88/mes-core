# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Schreibt die OpenAPI-Beschreibung als JSON – Grundlage der Frontend-Typen.

Aufruf (im Ordner backend): uv run python -m scripts.export_openapi ../frontend/openapi.json
"""

import json
import sys
from pathlib import Path

from pydantic import SecretStr

from app.config import Settings
from app.main import create_app


def main(target: Path) -> None:
    app = create_app(
        Settings(
            database_url=SecretStr("postgresql+asyncpg://export@localhost/export"),
            oidc_issuer="http://localhost:8081/realms/mes",
        )
    )
    target.write_text(
        json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
