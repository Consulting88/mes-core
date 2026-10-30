# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Auftragsimport: Protokolltabelle import_lauf (append-only), Rolle erp_import.

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-27
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES_ALT = "'admin', 'planer', 'werker', 'qualitaet'"
ROLES_NEU = "'admin', 'planer', 'werker', 'qualitaet', 'erp_import'"
_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _app_role() -> str:
    role = context.config.attributes.get("app_role") or os.environ.get("MES_DB_APP_ROLE", "mes_app")
    if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"Ungültiger Rollenname für die Anwendung: {role!r}")
    return role


def upgrade() -> None:
    op.drop_constraint(op.f("ck_personnel_rollen_gueltig"), "personnel", type_="check")
    op.create_check_constraint(
        op.f("ck_personnel_rollen_gueltig"), "personnel", f"rollen <@ ARRAY[{ROLES_NEU}]::text[]"
    )

    op.create_table(
        "import_lauf",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "zeitpunkt", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("quelle", sa.String(length=8), nullable=False),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.Column("dateiname", sa.String(length=255), nullable=True),
        sa.Column("zaehler", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("meldungen", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("quelle IN ('csv', 'rest', 'erp')", name=op.f("ck_import_lauf_quelle")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_lauf")),
    )
    op.create_index(op.f("ix_import_lauf_zeitpunkt"), "import_lauf", ["zeitpunkt"], unique=False)

    # Append-only wie change_log/event (Funktion mes_append_only aus 0001).
    op.execute(
        "CREATE TRIGGER import_lauf_append_only BEFORE UPDATE OR DELETE ON import_lauf "
        "FOR EACH ROW EXECUTE FUNCTION mes_append_only()"
    )
    op.execute(
        "CREATE TRIGGER import_lauf_append_only_truncate BEFORE TRUNCATE ON import_lauf "
        "FOR EACH STATEMENT EXECUTE FUNCTION mes_append_only()"
    )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT ON import_lauf TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("import_lauf")
    op.execute("UPDATE personnel SET rollen = array_remove(rollen, 'erp_import')")
    op.drop_constraint(op.f("ck_personnel_rollen_gueltig"), "personnel", type_="check")
    op.create_check_constraint(
        op.f("ck_personnel_rollen_gueltig"), "personnel", f"rollen <@ ARRAY[{ROLES_ALT}]::text[]"
    )
