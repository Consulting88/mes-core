# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Testplugin: eigene Tabelle mit Änderungslog.

Revision ID: notiz_0001
Revises:
Create Date: 2026-10-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.plugins.api import aenderungslog, rechte_vergeben

revision: str = "notiz_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "testplugin_notiz",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
    )
    rechte_vergeben("testplugin_notiz", ("SELECT", "INSERT"))
    aenderungslog("testplugin_notiz")


def downgrade() -> None:
    op.drop_table("testplugin_notiz")
