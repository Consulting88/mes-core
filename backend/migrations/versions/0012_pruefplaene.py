# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Prüfpläne und Prüfmerkmale.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-01
"""

import os
import re
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import context, op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDITED = ("pruefplan", "pruefmerkmal")
_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _app_role() -> str:
    role = context.config.attributes.get("app_role") or os.environ.get("MES_DB_APP_ROLE", "mes_app")
    if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"Ungültiger Rollenname für die Anwendung: {role!r}")
    return role


def _audit_columns() -> list[sa.Column[Any]]:
    return [
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "erstellt_am",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "geaendert_am",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "pruefplan",
        sa.Column("material_id", sa.Uuid(), nullable=False),
        sa.Column("anlass", sa.String(length=16), nullable=False),
        sa.Column("bezeichnung", sa.String(length=255), nullable=False),
        sa.Column("intervall_menge", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("aktiv", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_audit_columns(),
        sa.CheckConstraint(
            "anlass IN ('wareneingang', 'fertigung')", name=op.f("ck_pruefplan_anlass")
        ),
        sa.CheckConstraint(
            "intervall_menge IS NULL OR (anlass = 'fertigung' AND intervall_menge > 0)",
            name=op.f("ck_pruefplan_intervall_nur_fertigung"),
        ),
        sa.ForeignKeyConstraint(
            ["material_id"], ["material.id"], name=op.f("fk_pruefplan_material_id_material")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pruefplan")),
    )
    op.create_index(op.f("ix_pruefplan_material_id"), "pruefplan", ["material_id"], unique=False)
    op.create_index(
        "uq_pruefplan_aktiv_je_material_anlass",
        "pruefplan",
        ["material_id", "anlass"],
        unique=True,
        postgresql_where=sa.text("aktiv"),
    )
    op.create_table(
        "pruefmerkmal",
        sa.Column("pruefplan_id", sa.Uuid(), nullable=False),
        sa.Column("reihenfolge", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("art", sa.String(length=16), nullable=False),
        sa.Column("einheit", sa.String(length=16), server_default="", nullable=False),
        sa.Column("sollwert", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("toleranz_min", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("toleranz_max", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("stichprobe", sa.Integer(), server_default=sa.text("1"), nullable=False),
        *_audit_columns(),
        sa.CheckConstraint(
            "art IN ('quantitativ', 'attributiv')", name=op.f("ck_pruefmerkmal_art")
        ),
        sa.CheckConstraint("stichprobe BETWEEN 1 AND 50", name=op.f("ck_pruefmerkmal_stichprobe")),
        sa.ForeignKeyConstraint(
            ["pruefplan_id"],
            ["pruefplan.id"],
            name=op.f("fk_pruefmerkmal_pruefplan_id_pruefplan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pruefmerkmal")),
        sa.UniqueConstraint(
            "pruefplan_id", "reihenfolge", name=op.f("uq_pruefmerkmal_pruefplan_id_reihenfolge")
        ),
    )
    op.create_index(
        op.f("ix_pruefmerkmal_pruefplan_id"), "pruefmerkmal", ["pruefplan_id"], unique=False
    )

    for table in AUDITED:
        op.execute(
            f"CREATE TRIGGER {table}_change_log AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION mes_change_log()"
        )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE ON pruefplan TO {role};
                GRANT SELECT, INSERT, UPDATE, DELETE ON pruefmerkmal TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("pruefmerkmal")
    op.drop_table("pruefplan")
