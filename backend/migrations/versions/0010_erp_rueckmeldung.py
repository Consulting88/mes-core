# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung: Outbox-Tabelle für Mengen, Verbrauch und Endrückmeldung.

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-30
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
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
        "erp_rueckmeldung",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("nr", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("schluessel", sa.String(length=128), nullable=False),
        sa.Column("job_order_id", sa.Uuid(), nullable=False),
        sa.Column("art", sa.String(length=16), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="offen", nullable=False),
        sa.Column("versuche", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "naechster_versuch",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("letzter_fehler", sa.Text(), nullable=True),
        sa.Column("erp_beleg", sa.String(length=64), nullable=True),
        sa.Column(
            "angelegt_am",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("gesendet_am", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "art IN ('menge', 'verbrauch', 'abschluss')", name=op.f("ck_erp_rueckmeldung_art")
        ),
        sa.CheckConstraint(
            "status IN ('offen', 'gesendet', 'fehler', 'aufgegeben')",
            name=op.f("ck_erp_rueckmeldung_status"),
        ),
        sa.CheckConstraint(
            "versuche >= 0", name=op.f("ck_erp_rueckmeldung_versuche_nicht_negativ")
        ),
        sa.ForeignKeyConstraint(
            ["job_order_id"],
            ["job_order.id"],
            name=op.f("fk_erp_rueckmeldung_job_order_id_job_order"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_erp_rueckmeldung")),
        sa.UniqueConstraint("nr", name=op.f("uq_erp_rueckmeldung_nr")),
        sa.UniqueConstraint("schluessel", name=op.f("uq_erp_rueckmeldung_schluessel")),
    )
    op.create_index(op.f("ix_erp_rueckmeldung_job_order_id"), "erp_rueckmeldung", ["job_order_id"])
    op.create_index(
        "ix_erp_rueckmeldung_status_naechster_versuch",
        "erp_rueckmeldung",
        ["status", "naechster_versuch"],
    )

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE ON erp_rueckmeldung TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.drop_table("erp_rueckmeldung")
