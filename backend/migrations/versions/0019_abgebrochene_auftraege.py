# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offene Stillstände und Laufzeiten abgebrochener Aufträge schließen.

Bis Core 0.2 blieb beides beim Abbruch offen: Die Linie zählte in der OEE weiter als belegt,
und der nächste Auftrag ließ sich nicht unterbrechen. Ende ist der Zeitpunkt des Abbruchs.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Steht so als Benutzer im Änderungslog.
    op.execute("SELECT set_config('mes.benutzer', 'migration', true)")
    for tabelle, beginn in (("stillstand", "beginn"), ("job_response", "start")):
        op.execute(
            f"""
            UPDATE {tabelle} t
            SET ende = greatest(t.{beginn}, coalesce(
                    (SELECT max(e.zeitstempel) FROM event e
                     WHERE e.job_order_id = o.id AND e.typ = 'auftrag.abgebrochen'),
                    o.geaendert_am)),
                version = t.version + 1,
                geaendert_am = now()
            FROM job_order o
            WHERE o.id = t.job_order_id AND o.status = 'abgebrochen' AND t.ende IS NULL
            """
        )


def downgrade() -> None:
    """Nichts zu tun: Die geschlossenen Zeiten bleiben gültig."""
