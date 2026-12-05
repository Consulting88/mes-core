# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instandhaltung: Störmeldungen.

* ``stoermeldung``: Nummer ``STM-<Jahr>-<n>``, Linie/Maschine, offener Stillstand und Auftrag zum
  Zeitpunkt der Meldung, Status offen → in Arbeit → behoben mit Maßnahme. Änderungslog; die
  Anwendung darf nicht löschen.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-05
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0017"
down_revision: str | None = "0016"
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
        "stoermeldung",
        sa.Column("jahr", sa.Integer(), nullable=False),
        sa.Column("lfd", sa.Integer(), nullable=False),
        sa.Column("equipment_id", sa.Uuid(), nullable=False),
        sa.Column("stillstand_id", sa.Uuid(), nullable=True),
        sa.Column("job_order_id", sa.Uuid(), nullable=True),
        sa.Column("titel", sa.String(length=200), nullable=False),
        sa.Column("beschreibung", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="offen", nullable=False),
        sa.Column("gemeldet_von", sa.String(length=255), nullable=False),
        sa.Column("angenommen_von", sa.String(length=255), nullable=True),
        sa.Column("angenommen_am", sa.DateTime(timezone=True), nullable=True),
        sa.Column("behoben_von", sa.String(length=255), nullable=True),
        sa.Column("behoben_am", sa.DateTime(timezone=True), nullable=True),
        sa.Column("massnahme", sa.Text(), server_default="", nullable=False),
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
        sa.CheckConstraint(
            "status IN ('offen', 'in_arbeit', 'behoben')", name=op.f("ck_stoermeldung_status")
        ),
        sa.CheckConstraint("lfd >= 1", name=op.f("ck_stoermeldung_lfd_positiv")),
        sa.CheckConstraint(
            "(status = 'offen') = (angenommen_am IS NULL) OR status = 'behoben'",
            name=op.f("ck_stoermeldung_annahme_zeitpunkt"),
        ),
        sa.CheckConstraint(
            "(status = 'behoben') = (behoben_am IS NOT NULL AND massnahme <> '')",
            name=op.f("ck_stoermeldung_behebung_vollstaendig"),
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"], name=op.f("fk_stoermeldung_equipment_id_equipment")
        ),
        sa.ForeignKeyConstraint(
            ["job_order_id"], ["job_order.id"], name=op.f("fk_stoermeldung_job_order_id_job_order")
        ),
        sa.ForeignKeyConstraint(
            ["stillstand_id"],
            ["stillstand.id"],
            name=op.f("fk_stoermeldung_stillstand_id_stillstand"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stoermeldung")),
        sa.UniqueConstraint("jahr", "lfd", name=op.f("uq_stoermeldung_jahr_lfd")),
    )
    op.create_index(op.f("ix_stoermeldung_equipment_id"), "stoermeldung", ["equipment_id"])
    op.create_index("ix_stoermeldung_status", "stoermeldung", ["status"])
    op.execute(
        "CREATE TRIGGER stoermeldung_change_log AFTER INSERT OR UPDATE OR DELETE ON stoermeldung "
        "FOR EACH ROW EXECUTE FUNCTION mes_change_log()"
    )
    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE ON stoermeldung TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("stoermeldung")
