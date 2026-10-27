# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Personal: mehrere Rollen je Person (``rolle`` → ``rollen``).

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = "'admin', 'planer', 'werker', 'qualitaet'"


def upgrade() -> None:
    op.add_column(
        "personnel",
        sa.Column("rollen", sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
    )
    op.execute("UPDATE personnel SET rollen = ARRAY[rolle]")
    op.drop_constraint(op.f("ck_personnel_rolle"), "personnel", type_="check")
    op.drop_column("personnel", "rolle")
    op.create_check_constraint(
        op.f("ck_personnel_rollen_gueltig"), "personnel", f"rollen <@ ARRAY[{ROLES}]::text[]"
    )


def downgrade() -> None:
    op.add_column("personnel", sa.Column("rolle", sa.String(length=16), nullable=True))
    op.execute("UPDATE personnel SET rolle = coalesce(rollen[1], 'werker')")
    op.alter_column("personnel", "rolle", nullable=False)
    op.drop_constraint(op.f("ck_personnel_rollen_gueltig"), "personnel", type_="check")
    op.drop_column("personnel", "rollen")
    op.create_check_constraint(op.f("ck_personnel_rolle"), "personnel", f"rolle IN ({ROLES})")
