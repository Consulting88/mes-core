# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ERP-Rückmeldung: Beginn der Buchung vermerken, Status „unklar“.

Bis Core 0.3 wurden auch Buchungen mit unbekanntem Ausgang (z. B. Zeitüberschreitung) blind
wiederholt. Gescheiterte Einträge, deren letzter Fehler das nicht ausschließt, werden deshalb
„unklar“: Der Worker sucht den Beleg im ERP, sonst entscheidet ein Mensch.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS = op.f("ck_erp_rueckmeldung_status")
SICHER_NICHT_GEBUCHT = (
    "SapFehler:",
    "ErpNichtErreichbar: SAP-Mock:",
    "ErpNichtErreichbar: SAP nicht erreichbar: ConnectError",
    "ErpNichtErreichbar: SAP nicht erreichbar: ConnectTimeout",
    "ErpNichtErreichbar: SAP liefert kein CSRF-Token",
    "ErpNichtErreichbar: SAP lehnt das CSRF-Token ab",
    "ErpNichtErreichbar: SAP HTTP 401",
    "ErpNichtErreichbar: SAP HTTP 403",
    "ErpNichtErreichbar: SAP HTTP 429",
)
"""Anfänge der Fehlertexte aus Core 0.3, bei denen der letzte Versuch nichts gebucht hat.

Frühere Versuche desselben Eintrags sind nicht gespeichert; vor jedem Buchen sucht der Worker
deshalb weiterhin zuerst den Beleg. Das Backend von 0.3 muss während der Migration stehen.
"""


def upgrade() -> None:
    op.add_column(
        "erp_rueckmeldung",
        sa.Column("buchung_begonnen_am", sa.DateTime(timezone=True), nullable=True),
    )
    op.drop_constraint(STATUS, "erp_rueckmeldung", type_="check")
    op.create_check_constraint(
        STATUS,
        "erp_rueckmeldung",
        "status IN ('offen', 'gesendet', 'fehler', 'aufgegeben', 'unklar')",
    )
    op.execute(
        sa.text(
            """
            UPDATE erp_rueckmeldung
            SET status = 'unklar', buchung_begonnen_am = now(), naechster_versuch = now()
            WHERE (status IN ('fehler', 'aufgegeben')
                   OR (status = 'offen' AND letzter_fehler IS NOT NULL))
              AND NOT (coalesce(letzter_fehler, '') ^@ ANY (:sicher))
            """
        ).bindparams(sa.bindparam("sicher", list(SICHER_NICHT_GEBUCHT), sa.ARRAY(sa.Text())))
    )


def downgrade() -> None:
    # Ohne den Status wird nichts mehr von selbst gesendet, nur noch von Hand.
    op.execute(
        "UPDATE erp_rueckmeldung SET status = 'aufgegeben' WHERE buchung_begonnen_am IS NOT NULL"
    )
    op.drop_constraint(STATUS, "erp_rueckmeldung", type_="check")
    op.create_check_constraint(
        STATUS, "erp_rueckmeldung", "status IN ('offen', 'gesendet', 'fehler', 'aufgegeben')"
    )
    op.drop_column("erp_rueckmeldung", "buchung_begonnen_am")
