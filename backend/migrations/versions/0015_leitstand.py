# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leitstand: Reihenfolge der Aufträge je Linie.

* ``job_order.reihenfolge``: Position in der Warteschlange der Linie; leer = nicht eingeplant.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("job_order", sa.Column("reihenfolge", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_job_order_reihenfolge_positiv"),
        "job_order",
        "reihenfolge IS NULL OR reihenfolge >= 1",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_job_order_reihenfolge_positiv"), "job_order", type_="check")
    op.drop_column("job_order", "reihenfolge")
