# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rezeptur: Idealleistung (Menge je Stunde) als Grundlage der OEE-Leistung.

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "operations_definition",
        sa.Column("ideal_leistung_je_h", sa.Numeric(18, 6), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_operations_definition_ideal_leistung_positiv"),
        "operations_definition",
        "ideal_leistung_je_h > 0",
    )
    # Für die OEE-Abfragen: Stillstände und Buchungen je Zeitraum.
    op.create_index("ix_stillstand_equipment_beginn", "stillstand", ["equipment_id", "beginn"])
    op.create_index("ix_mengen_buchung_zeitpunkt", "mengen_buchung", ["zeitpunkt"])


def downgrade() -> None:
    op.drop_index("ix_mengen_buchung_zeitpunkt", "mengen_buchung")
    op.drop_index("ix_stillstand_equipment_beginn", "stillstand")
    op.drop_constraint(
        op.f("ck_operations_definition_ideal_leistung_positiv"),
        "operations_definition",
        type_="check",
    )
    op.drop_column("operations_definition", "ideal_leistung_je_h")
