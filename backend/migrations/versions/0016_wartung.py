# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instandhaltung: Wartungspläne und durchgeführte Wartungen.

* ``wartungsplan``: Intervall nach Tagen, Betriebsstunden oder Stückzahl je Linie/Maschine.
* ``wartung``: Historie der Durchführungen; die Anwendung darf nur anlegen.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-05
"""

import os
import re
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import context, op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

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
        "wartungsplan",
        sa.Column("equipment_id", sa.Uuid(), nullable=False),
        sa.Column("bezeichnung", sa.String(length=200), nullable=False),
        sa.Column("anweisung", sa.Text(), server_default="", nullable=False),
        sa.Column("intervall_art", sa.String(length=16), nullable=False),
        sa.Column("intervall", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column(
            "vorwarnung",
            sa.Numeric(precision=12, scale=3),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "bezug", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("aktiv", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_audit_columns(),
        sa.CheckConstraint(
            "intervall_art IN ('tage', 'betriebsstunden', 'stueckzahl')",
            name=op.f("ck_wartungsplan_intervall_art"),
        ),
        sa.CheckConstraint("intervall > 0", name=op.f("ck_wartungsplan_intervall_positiv")),
        sa.CheckConstraint(
            "vorwarnung >= 0 AND vorwarnung < intervall",
            name=op.f("ck_wartungsplan_vorwarnung_im_intervall"),
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"], name=op.f("fk_wartungsplan_equipment_id_equipment")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wartungsplan")),
        sa.UniqueConstraint(
            "equipment_id", "bezeichnung", name=op.f("uq_wartungsplan_equipment_id_bezeichnung")
        ),
    )
    op.create_index(op.f("ix_wartungsplan_equipment_id"), "wartungsplan", ["equipment_id"])

    op.create_table(
        "wartung",
        sa.Column("wartungsplan_id", sa.Uuid(), nullable=False),
        sa.Column(
            "zeitpunkt", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.Column("kommentar", sa.Text(), server_default="", nullable=False),
        sa.Column("stand", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("faelligkeit", sa.String(length=16), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            "faelligkeit IN ('ok', 'bald', 'faellig', 'ueberfaellig')",
            name=op.f("ck_wartung_faelligkeit"),
        ),
        sa.ForeignKeyConstraint(
            ["wartungsplan_id"],
            ["wartungsplan.id"],
            name=op.f("fk_wartung_wartungsplan_id_wartungsplan"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wartung")),
    )
    op.create_index("ix_wartung_plan_zeitpunkt", "wartung", ["wartungsplan_id", "zeitpunkt"])

    for tabelle in ("wartungsplan", "wartung"):
        op.execute(
            f"CREATE TRIGGER {tabelle}_change_log AFTER INSERT OR UPDATE OR DELETE ON {tabelle} "
            "FOR EACH ROW EXECUTE FUNCTION mes_change_log()"
        )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE ON wartungsplan TO {role};
                GRANT SELECT, INSERT ON wartung TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("wartung")
    op.drop_table("wartungsplan")
