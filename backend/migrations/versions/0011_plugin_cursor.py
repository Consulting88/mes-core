# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin-Schnittstelle: eigener Event-Cursor je Plugin für ``on_event``.

Die Zeile entsteht beim ersten Lauf des Plugins (ab dem dann aktuellen Event-Stand).

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-30
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _app_role() -> str:
    role = context.config.attributes.get("app_role") or os.environ.get("MES_DB_APP_ROLE", "mes_app")
    if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"Ungültiger Rollenname für die Anwendung: {role!r}")
    return role


def upgrade() -> None:
    op.create_table(
        "plugin_cursor",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("nr", sa.BigInteger(), nullable=False),
        sa.Column("versuche", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "naechster_versuch",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("letzter_fehler", sa.Text(), nullable=True),
        sa.Column(
            "aktualisiert_am",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("versuche >= 0", name=op.f("ck_plugin_cursor_versuche_nicht_negativ")),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_plugin_cursor")),
    )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE ON plugin_cursor TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("plugin_cursor")
