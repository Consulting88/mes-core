# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qualitätsmanagement: Abweichungen (Deviations).

* ``abweichung``: gemeldet (manuell oder automatisch nach Prüfung n. i. O. bzw. Schrittquittung
  außerhalb der Toleranz), klassifiziert und mit Ursache und Maßnahme abgeschlossen.
  Änderungslog wie alle Bewegungsdaten; die Anwendung darf nicht löschen.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-04
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0014"
down_revision: str | None = "0013"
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
        "abweichung",
        sa.Column("jahr", sa.Integer(), nullable=False),
        sa.Column("lfd", sa.Integer(), nullable=False),
        sa.Column("titel", sa.String(length=200), nullable=False),
        sa.Column("beschreibung", sa.Text(), nullable=False),
        sa.Column("quelle", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="offen", nullable=False),
        sa.Column("klasse", sa.String(length=16), nullable=True),
        sa.Column("job_order_id", sa.Uuid(), nullable=True),
        sa.Column("lot_id", sa.Uuid(), nullable=True),
        sa.Column("equipment_id", sa.Uuid(), nullable=True),
        sa.Column("pruefung_id", sa.Uuid(), nullable=True),
        sa.Column("schritt_quittung_id", sa.Uuid(), nullable=True),
        sa.Column("gemeldet_von", sa.String(length=255), nullable=False),
        sa.Column("ursache", sa.Text(), server_default="", nullable=False),
        sa.Column("massnahme", sa.Text(), server_default="", nullable=False),
        sa.Column("abgeschlossen_von", sa.String(length=255), nullable=True),
        sa.Column("abgeschlossen_am", sa.DateTime(timezone=True), nullable=True),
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
            "status IN ('offen', 'in_bearbeitung', 'abgeschlossen')",
            name=op.f("ck_abweichung_status"),
        ),
        sa.CheckConstraint(
            "klasse IN ('gering', 'bedeutend', 'kritisch')", name=op.f("ck_abweichung_klasse")
        ),
        sa.CheckConstraint(
            "quelle IN ('manuell', 'pruefung', 'sollwert')", name=op.f("ck_abweichung_quelle")
        ),
        sa.CheckConstraint("lfd >= 1", name=op.f("ck_abweichung_lfd_positiv")),
        sa.CheckConstraint(
            "(status = 'abgeschlossen') = (abgeschlossen_am IS NOT NULL)",
            name=op.f("ck_abweichung_abschluss_zeitpunkt"),
        ),
        sa.CheckConstraint(
            "status <> 'abgeschlossen' OR "
            "(klasse IS NOT NULL AND ursache <> '' AND massnahme <> '')",
            name=op.f("ck_abweichung_abschluss_vollstaendig"),
        ),
        sa.CheckConstraint(
            "(quelle = 'pruefung') = (pruefung_id IS NOT NULL)",
            name=op.f("ck_abweichung_quelle_pruefung"),
        ),
        sa.CheckConstraint(
            "(quelle = 'sollwert') = (schritt_quittung_id IS NOT NULL)",
            name=op.f("ck_abweichung_quelle_sollwert"),
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"], name=op.f("fk_abweichung_equipment_id_equipment")
        ),
        sa.ForeignKeyConstraint(
            ["job_order_id"], ["job_order.id"], name=op.f("fk_abweichung_job_order_id_job_order")
        ),
        sa.ForeignKeyConstraint(
            ["lot_id"], ["material_lot.id"], name=op.f("fk_abweichung_lot_id_material_lot")
        ),
        sa.ForeignKeyConstraint(
            ["pruefung_id"], ["pruefung.id"], name=op.f("fk_abweichung_pruefung_id_pruefung")
        ),
        sa.ForeignKeyConstraint(
            ["schritt_quittung_id"],
            ["schritt_quittung.id"],
            name=op.f("fk_abweichung_schritt_quittung_id_schritt_quittung"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_abweichung")),
        sa.UniqueConstraint("jahr", "lfd", name=op.f("uq_abweichung_jahr_lfd")),
        sa.UniqueConstraint("pruefung_id", name=op.f("uq_abweichung_pruefung_id")),
        sa.UniqueConstraint("schritt_quittung_id", name=op.f("uq_abweichung_schritt_quittung_id")),
    )
    op.create_index(op.f("ix_abweichung_job_order_id"), "abweichung", ["job_order_id"])
    op.create_index(op.f("ix_abweichung_lot_id"), "abweichung", ["lot_id"])
    op.create_index("ix_abweichung_status", "abweichung", ["status"])

    op.execute(
        "CREATE TRIGGER abweichung_change_log AFTER INSERT OR UPDATE OR DELETE ON abweichung "
        "FOR EACH ROW EXECUTE FUNCTION mes_change_log()"
    )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE ON abweichung TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("abweichung")
