# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Maschinendaten: aktuelle Tag-Werte, Edge-Status, Event-Weiterleitung nach MQTT.

* ``tag_value`` darf ``bad`` ohne Wert speichern (Gerät gestört = Lücke mit Grund).
* ``tag_aktuell``: letzter Wert und Einheit je Tag – schnelle Live-Anzeige ohne Zeitreihen-Scan.
* ``edge_status``: letzter Heartbeat je Edge-Konnektor.
* ``event.nr``: fortlaufende Nummer; ``mqtt_cursor`` merkt sich, bis wohin gesendet wurde
  (die Event-Tabelle selbst bleibt append-only).
* Kompression der Zeitreihe nach 7 Tagen. Die Aufbewahrung setzt ``scripts/zeitreihen.py``.

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-30
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


def _app_role() -> str:
    role = context.config.attributes.get("app_role") or os.environ.get("MES_DB_APP_ROLE", "mes_app")
    if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"Ungültiger Rollenname für die Anwendung: {role!r}")
    return role


def upgrade() -> None:
    op.drop_constraint(op.f("ck_tag_value_wert_vorhanden"), "tag_value", type_="check")
    op.create_check_constraint(
        op.f("ck_tag_value_wert_vorhanden"),
        "tag_value",
        "wert IS NOT NULL OR wert_text IS NOT NULL OR qualitaet = 'bad'",
    )

    op.create_table(
        "tag_aktuell",
        sa.Column("equipment_id", sa.Uuid(), nullable=False),
        sa.Column("tag", sa.String(length=128), nullable=False),
        sa.Column("einheit", sa.String(length=32), nullable=True),
        sa.Column("zeit", sa.DateTime(timezone=True), nullable=False),
        sa.Column("wert", sa.Float(), nullable=True),
        sa.Column("wert_text", sa.Text(), nullable=True),
        sa.Column("qualitaet", sa.String(length=16), nullable=False),
        sa.CheckConstraint(
            "qualitaet IN ('good', 'uncertain', 'bad')", name=op.f("ck_tag_aktuell_qualitaet")
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"],
            ["equipment.id"],
            name=op.f("fk_tag_aktuell_equipment_id_equipment"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("equipment_id", "tag", name=op.f("pk_tag_aktuell")),
    )
    op.create_table(
        "edge_status",
        sa.Column("edge_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("zeit", sa.DateTime(timezone=True), nullable=False),
        sa.Column("puffer", sa.Integer(), nullable=True),
        sa.Column(
            "empfangen_am",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("status IN ('online', 'offline')", name=op.f("ck_edge_status_status")),
        sa.PrimaryKeyConstraint("edge_id", name=op.f("pk_edge_status")),
    )

    op.add_column(
        "event",
        sa.Column("nr", sa.BigInteger(), sa.Identity(always=True), nullable=False),
    )
    op.create_unique_constraint(op.f("uq_event_nr"), "event", ["nr"])
    op.create_table(
        "mqtt_cursor",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("nr", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_mqtt_cursor")),
    )
    # Ab Installation senden – ältere Events wurden nie erwartet.
    op.execute(
        "INSERT INTO mqtt_cursor (name, nr) SELECT 'events', coalesce(max(nr), 0) FROM event"
    )

    op.execute(
        "ALTER TABLE tag_value SET (timescaledb.compress, "
        "timescaledb.compress_segmentby = 'equipment_id, tag', "
        "timescaledb.compress_orderby = 'zeit DESC')"
    )
    op.execute("SELECT add_compression_policy('tag_value', INTERVAL '7 days')")

    role = _app_role()
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                GRANT SELECT, INSERT, UPDATE ON tag_aktuell, edge_status, mqtt_cursor TO {role};
            ELSE
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
            END IF;
        END
        $$
        """
    )


def downgrade() -> None:
    op.execute("SELECT remove_retention_policy('tag_value', if_exists => true)")
    op.execute("SELECT remove_compression_policy('tag_value', if_exists => true)")
    op.execute(
        "SELECT decompress_chunk(c, if_not_compressed => true) FROM show_chunks('tag_value') c"
    )
    op.execute("ALTER TABLE tag_value SET (timescaledb.compress = false)")
    op.drop_table("mqtt_cursor")
    op.drop_constraint(op.f("uq_event_nr"), "event", type_="unique")
    op.drop_column("event", "nr")
    op.drop_table("edge_status")
    op.drop_table("tag_aktuell")
    op.execute("DELETE FROM tag_value WHERE wert IS NULL AND wert_text IS NULL")
    op.drop_constraint(op.f("ck_tag_value_wert_vorhanden"), "tag_value", type_="check")
    op.create_check_constraint(
        op.f("ck_tag_value_wert_vorhanden"),
        "tag_value",
        "wert IS NOT NULL OR wert_text IS NOT NULL",
    )
