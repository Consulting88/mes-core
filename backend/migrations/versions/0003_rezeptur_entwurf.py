# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rezepturen: höchstens ein Entwurf je Material; Sollparameter als Liste; Stücklisten-Position.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("segment", "sollparameter", server_default=sa.text("'[]'::jsonb"))
    op.execute("UPDATE segment SET sollparameter = '[]'::jsonb WHERE sollparameter = '{}'::jsonb")
    op.add_column(
        "material_spec",
        sa.Column("position", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_index(
        "uq_operations_definition_entwurf",
        "operations_definition",
        ["material_id"],
        unique=True,
        postgresql_where=sa.text("status = 'entwurf'"),
    )


def downgrade() -> None:
    op.drop_index("uq_operations_definition_entwurf", table_name="operations_definition")
    op.drop_column("material_spec", "position")
    op.execute("UPDATE segment SET sollparameter = '{}'::jsonb WHERE sollparameter = '[]'::jsonb")
    op.alter_column("segment", "sollparameter", server_default=sa.text("'{}'::jsonb"))
