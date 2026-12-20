# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Einmalige Signaturanforderungen: eine Passworteingabe, eine Unterschrift.

Kurzlebige technische Daten ohne Änderungslog; die Signatur selbst speichert das Plugin.

Revision ID: 0021
Revises: 0019
Create Date: 2026-12-20
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0021"
down_revision: str | None = "0019"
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
        "signatur_anforderung",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "ausgestellt_am",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ausfuehrender_sub", sa.String(length=255), nullable=True),
        sa.Column("bedeutung", sa.Text(), nullable=False),
        sa.Column("anfrage_hash", sa.String(length=64), nullable=False),
        sa.Column("anmeldung_nach", sa.BigInteger(), nullable=False),
        sa.Column("eingeloest_am", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unterzeichner_sub", sa.String(length=255), nullable=True),
        sa.Column("auth_time", sa.BigInteger(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_signatur_anforderung")),
        sa.UniqueConstraint(
            "unterzeichner_sub",
            "auth_time",
            name=op.f("uq_signatur_anforderung_unterzeichner_sub_auth_time"),
        ),
    )
    op.create_index(
        op.f("ix_signatur_anforderung_ausgestellt_am"), "signatur_anforderung", ["ausgestellt_am"]
    )

    role = _app_role()
    # Die Anwendung kann eine Anforderung einlösen, aber nicht umschreiben.
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, DELETE ON signatur_anforderung TO {role};
                GRANT UPDATE (eingeloest_am, unterzeichner_sub, auth_time)
                    ON signatur_anforderung TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("signatur_anforderung")
