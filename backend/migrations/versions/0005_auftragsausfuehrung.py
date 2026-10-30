# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Auftragsausführung: Stillstände, Schrittquittungen, Mengenbuchungen.

Revision ID: 0005
Revises: 0004
Create Date: 2026-10-30
"""

import os
import re
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AUDITED = ("stillstandsgrund", "stillstand", "schritt_quittung")
_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")

# Standard-Stillstandsgründe: bei jeder Installation vorhanden, in den Stammdaten änderbar.
STANDARD_GRUENDE = (
    ("MATERIAL", "Materialmangel", False),
    ("RUESTEN", "Rüsten / Umstellen", False),
    ("REINIGUNG", "Reinigung", False),
    ("STOERUNG", "Technische Störung", False),
    ("FREIGABE", "Warten auf Freigabe (Qualität)", False),
    ("PERSONAL", "Fehlendes Personal", False),
    ("PAUSE", "Pause", True),
    ("WARTUNG", "Geplante Wartung", True),
)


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
    op.create_unique_constraint(
        op.f("uq_job_response_job_order_id"), "job_response", ["job_order_id"]
    )
    op.create_index(
        "uq_job_order_aktiv_je_linie",
        "job_order",
        ["equipment_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('laufend', 'unterbrochen')"),
    )

    op.create_table(
        "stillstandsgrund",
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("bezeichnung", sa.String(length=255), nullable=False),
        sa.Column("geplant", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("aktiv", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stillstandsgrund")),
        sa.UniqueConstraint("code", name=op.f("uq_stillstandsgrund_code")),
    )
    op.create_table(
        "mengen_buchung",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_order_id", sa.Uuid(), nullable=False),
        sa.Column(
            "zeitpunkt", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("menge", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("ausschuss", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("kommentar", sa.Text(), server_default="", nullable=False),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.CheckConstraint(
            "menge <> 0 OR ausschuss <> 0", name=op.f("ck_mengen_buchung_nicht_leer")
        ),
        sa.ForeignKeyConstraint(
            ["job_order_id"],
            ["job_order.id"],
            name=op.f("fk_mengen_buchung_job_order_id_job_order"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mengen_buchung")),
    )
    op.create_index(
        op.f("ix_mengen_buchung_job_order_id"), "mengen_buchung", ["job_order_id"], unique=False
    )
    op.create_table(
        "schritt_quittung",
        sa.Column("job_order_id", sa.Uuid(), nullable=False),
        sa.Column("segment_id", sa.Uuid(), nullable=False),
        sa.Column("reihenfolge", sa.Integer(), nullable=False),
        sa.Column(
            "quittiert_am",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.Column(
            "istwerte",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("abweichung", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("kommentar", sa.Text(), server_default="", nullable=False),
        *_audit_columns(),
        sa.ForeignKeyConstraint(
            ["job_order_id"],
            ["job_order.id"],
            name=op.f("fk_schritt_quittung_job_order_id_job_order"),
        ),
        sa.ForeignKeyConstraint(
            ["segment_id"], ["segment.id"], name=op.f("fk_schritt_quittung_segment_id_segment")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_schritt_quittung")),
        sa.UniqueConstraint(
            "job_order_id",
            "segment_id",
            name=op.f("uq_schritt_quittung_job_order_id_segment_id"),
        ),
    )
    op.create_index(
        op.f("ix_schritt_quittung_job_order_id"), "schritt_quittung", ["job_order_id"], unique=False
    )
    op.create_table(
        "stillstand",
        sa.Column("equipment_id", sa.Uuid(), nullable=False),
        sa.Column("job_order_id", sa.Uuid(), nullable=True),
        sa.Column("grund_id", sa.Uuid(), nullable=False),
        sa.Column("beginn", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ende", sa.DateTime(timezone=True), nullable=True),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.Column("kommentar", sa.Text(), server_default="", nullable=False),
        *_audit_columns(),
        sa.CheckConstraint(
            "ende IS NULL OR ende >= beginn", name=op.f("ck_stillstand_ende_nach_beginn")
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"], name=op.f("fk_stillstand_equipment_id_equipment")
        ),
        sa.ForeignKeyConstraint(
            ["grund_id"],
            ["stillstandsgrund.id"],
            name=op.f("fk_stillstand_grund_id_stillstandsgrund"),
        ),
        sa.ForeignKeyConstraint(
            ["job_order_id"], ["job_order.id"], name=op.f("fk_stillstand_job_order_id_job_order")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stillstand")),
    )
    op.create_index(
        op.f("ix_stillstand_equipment_id"), "stillstand", ["equipment_id"], unique=False
    )
    op.create_index(
        op.f("ix_stillstand_job_order_id"), "stillstand", ["job_order_id"], unique=False
    )
    op.create_index(
        "uq_stillstand_offen_je_linie",
        "stillstand",
        ["equipment_id"],
        unique=True,
        postgresql_where=sa.text("ende IS NULL"),
    )

    for table in AUDITED:
        op.execute(
            f"CREATE TRIGGER {table}_change_log AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION mes_change_log()"
        )
    op.execute(
        "CREATE TRIGGER mengen_buchung_append_only BEFORE UPDATE OR DELETE ON mengen_buchung "
        "FOR EACH ROW EXECUTE FUNCTION mes_append_only()"
    )
    op.execute(
        "CREATE TRIGGER mengen_buchung_append_only_truncate BEFORE TRUNCATE ON mengen_buchung "
        "FOR EACH STATEMENT EXECUTE FUNCTION mes_append_only()"
    )

    # Standardgründe; im Änderungslog als "migration" gekennzeichnet.
    op.execute("SELECT set_config('mes.benutzer', 'migration', true)")
    grund = sa.table(
        "stillstandsgrund",
        sa.column("code", sa.String),
        sa.column("bezeichnung", sa.String),
        sa.column("geplant", sa.Boolean),
    )
    op.bulk_insert(
        grund,
        [{"code": c, "bezeichnung": b, "geplant": g} for c, b, g in STANDARD_GRUENDE],
    )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE
                    ON stillstandsgrund, stillstand, schritt_quittung TO {role};
                GRANT SELECT, INSERT ON mengen_buchung TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    for table in ("stillstand", "schritt_quittung", "mengen_buchung", "stillstandsgrund"):
        op.drop_table(table)
    op.drop_index("uq_job_order_aktiv_je_linie", table_name="job_order")
    op.drop_constraint(op.f("uq_job_response_job_order_id"), "job_response", type_="unique")
