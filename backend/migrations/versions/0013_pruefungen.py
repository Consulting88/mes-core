# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Prüfungen (Prüfergebnisse) je Charge oder Auftrag.

* ``pruefung``: eine Prüfung zu einer Charge (Wareneingang) oder einem Auftrag (Fertigung).
  Append-only; die ID kommt vom Client (Idempotenz).
* ``pruefung_merkmal``: Ergebnis je Prüfmerkmal mit den Grenzen zum Prüfzeitpunkt.
  Append-only.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-02
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPEND_ONLY = ("pruefung", "pruefung_merkmal")
_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _app_role() -> str:
    role = context.config.attributes.get("app_role") or os.environ.get("MES_DB_APP_ROLE", "mes_app")
    if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"Ungültiger Rollenname für die Anwendung: {role!r}")
    return role


def upgrade() -> None:
    op.create_table(
        "pruefung",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("pruefplan_id", sa.Uuid(), nullable=False),
        sa.Column("anlass", sa.String(length=16), nullable=False),
        sa.Column("material_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("job_order_id", sa.Uuid(), nullable=True),
        sa.Column(
            "zeitpunkt",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.Column("io", sa.Boolean(), nullable=False),
        sa.Column("kommentar", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint(
            "(anlass = 'wareneingang' AND lot_id IS NOT NULL AND job_order_id IS NULL) "
            "OR (anlass = 'fertigung' AND job_order_id IS NOT NULL)",
            name=op.f("ck_pruefung_bezug"),
        ),
        sa.CheckConstraint(
            "anlass IN ('wareneingang', 'fertigung')", name=op.f("ck_pruefung_anlass")
        ),
        sa.ForeignKeyConstraint(
            ["job_order_id"], ["job_order.id"], name=op.f("fk_pruefung_job_order_id_job_order")
        ),
        sa.ForeignKeyConstraint(
            ["lot_id"], ["material_lot.id"], name=op.f("fk_pruefung_lot_id_material_lot")
        ),
        sa.ForeignKeyConstraint(
            ["material_id"], ["material.id"], name=op.f("fk_pruefung_material_id_material")
        ),
        sa.ForeignKeyConstraint(
            ["pruefplan_id"], ["pruefplan.id"], name=op.f("fk_pruefung_pruefplan_id_pruefplan")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pruefung")),
    )
    op.create_index(op.f("ix_pruefung_job_order_id"), "pruefung", ["job_order_id"])
    op.create_index(op.f("ix_pruefung_lot_id"), "pruefung", ["lot_id"])
    op.create_index("ix_pruefung_material_zeitpunkt", "pruefung", ["material_id", "zeitpunkt"])

    op.create_table(
        "pruefung_merkmal",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("pruefung_id", sa.Uuid(), nullable=False),
        sa.Column("reihenfolge", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("art", sa.String(length=16), nullable=False),
        sa.Column("einheit", sa.String(length=16), server_default="", nullable=False),
        sa.Column("sollwert", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("toleranz_min", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("toleranz_max", sa.Numeric(precision=18, scale=6), nullable=True),
        sa.Column("stichprobe", sa.Integer(), nullable=False),
        sa.Column(
            "werte",
            sa.ARRAY(sa.Numeric(precision=18, scale=6)),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("fehlerhaft", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("io", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "art IN ('quantitativ', 'attributiv')", name=op.f("ck_pruefung_merkmal_art")
        ),
        sa.CheckConstraint(
            "fehlerhaft >= 0", name=op.f("ck_pruefung_merkmal_fehlerhaft_nicht_negativ")
        ),
        sa.ForeignKeyConstraint(
            ["pruefung_id"], ["pruefung.id"], name=op.f("fk_pruefung_merkmal_pruefung_id_pruefung")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pruefung_merkmal")),
        sa.UniqueConstraint(
            "pruefung_id", "reihenfolge", name=op.f("uq_pruefung_merkmal_pruefung_id_reihenfolge")
        ),
    )
    op.create_index(op.f("ix_pruefung_merkmal_pruefung_id"), "pruefung_merkmal", ["pruefung_id"])

    for table in APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE "
            f"ON {table} FOR EACH ROW EXECUTE FUNCTION mes_append_only()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_append_only_truncate BEFORE TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION mes_append_only()"
        )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT ON pruefung, pruefung_merkmal TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("pruefung_merkmal")
    op.drop_table("pruefung")
