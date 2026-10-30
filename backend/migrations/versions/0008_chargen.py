# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chargen: Erzeugnis-Charge je Auftrag, Verbrauchsbuchungen, Genealogie je Auftrag.

* ``material_lot.auftrag_id``: die Charge, die ein Auftrag erzeugt (höchstens eine).
* ``material_verbrauch``: Entnahme aus einer Charge am Auftrag. Append-only; die ID kommt
  vom Terminal (Idempotenz), Korrekturen sind negative Mengen.
* ``lot_genealogy``: eine Kante je Rohstoff-Charge, Erzeugnis-Charge und Auftrag.

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-30
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _app_role() -> str:
    role = context.config.attributes.get("app_role") or os.environ.get("MES_DB_APP_ROLE", "mes_app")
    if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"Ungültiger Rollenname für die Anwendung: {role!r}")
    return role


def upgrade() -> None:
    op.add_column("material_lot", sa.Column("auftrag_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_material_lot_auftrag_id_job_order"),
        "material_lot",
        "job_order",
        ["auftrag_id"],
        ["id"],
    )
    op.create_index(op.f("ix_material_lot_auftrag_id"), "material_lot", ["auftrag_id"], unique=True)
    op.create_unique_constraint(
        op.f("uq_lot_genealogy_parent_lot_id_child_lot_id_auftrag_id"),
        "lot_genealogy",
        ["parent_lot_id", "child_lot_id", "auftrag_id"],
    )

    op.create_table(
        "material_verbrauch",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_order_id", sa.Uuid(), nullable=False),
        sa.Column("lot_id", sa.Uuid(), nullable=False),
        sa.Column("menge", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("kommentar", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "zeitpunkt", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.CheckConstraint("menge <> 0", name=op.f("ck_material_verbrauch_nicht_leer")),
        sa.ForeignKeyConstraint(
            ["job_order_id"],
            ["job_order.id"],
            name=op.f("fk_material_verbrauch_job_order_id_job_order"),
        ),
        sa.ForeignKeyConstraint(
            ["lot_id"], ["material_lot.id"], name=op.f("fk_material_verbrauch_lot_id_material_lot")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material_verbrauch")),
    )
    op.create_index(
        op.f("ix_material_verbrauch_job_order_id"), "material_verbrauch", ["job_order_id"]
    )
    op.create_index(op.f("ix_material_verbrauch_lot_id"), "material_verbrauch", ["lot_id"])
    op.execute(
        "CREATE TRIGGER material_verbrauch_append_only BEFORE UPDATE OR DELETE "
        "ON material_verbrauch FOR EACH ROW EXECUTE FUNCTION mes_append_only()"
    )
    op.execute(
        "CREATE TRIGGER material_verbrauch_append_only_truncate BEFORE TRUNCATE "
        "ON material_verbrauch FOR EACH STATEMENT EXECUTE FUNCTION mes_append_only()"
    )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT ON material_verbrauch TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("material_verbrauch")
    op.drop_constraint(
        op.f("uq_lot_genealogy_parent_lot_id_child_lot_id_auftrag_id"),
        "lot_genealogy",
        type_="unique",
    )
    op.drop_index(op.f("ix_material_lot_auftrag_id"), table_name="material_lot")
    op.drop_constraint(
        op.f("fk_material_lot_auftrag_id_job_order"), "material_lot", type_="foreignkey"
    )
    op.drop_column("material_lot", "auftrag_id")
