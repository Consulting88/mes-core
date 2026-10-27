# SPDX-FileCopyrightText: 2026 Tedex
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Initiales Schema: ISA-95-Kern, TimescaleDB-Hypertable, append-only Änderungslog.

Revision ID: 0001
Revises:
Create Date: 2026-10-27
"""

import os
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Bewusst eingefroren statt aus app.db.models importiert: Migrationen dürfen sich nicht ändern.
AUDITED_TABLES = (
    "equipment",
    "job_order",
    "job_response",
    "lot_genealogy",
    "material",
    "material_lot",
    "material_spec",
    "operations_definition",
    "personnel",
    "segment",
)
APPEND_ONLY_TABLES = ("change_log", "event")

_ROLE_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")

CHANGE_LOG_FUNCTION = """
CREATE FUNCTION mes_change_log() RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_alt jsonb;
    v_neu jsonb;
    v_id uuid;
BEGIN
    IF TG_OP = 'INSERT' THEN
        v_neu := to_jsonb(NEW);
        v_id := NEW.id;
    ELSIF TG_OP = 'UPDATE' THEN
        -- Nur geänderte Felder protokollieren.
        SELECT jsonb_object_agg(n.key, o.value), jsonb_object_agg(n.key, n.value)
          INTO v_alt, v_neu
          FROM jsonb_each(to_jsonb(NEW)) AS n
          JOIN jsonb_each(to_jsonb(OLD)) AS o USING (key)
         WHERE n.value IS DISTINCT FROM o.value;
        IF v_neu IS NULL THEN
            RETURN NULL;
        END IF;
        v_id := NEW.id;
    ELSE
        v_alt := to_jsonb(OLD);
        v_id := OLD.id;
    END IF;

    INSERT INTO change_log
        (benutzer, db_benutzer, aktion, tabelle, datensatz_id, alt, neu, transaktion_id)
    VALUES (
        coalesce(nullif(current_setting('mes.benutzer', true), ''), 'unbekannt'),
        session_user,
        TG_OP,
        TG_TABLE_NAME,
        v_id,
        v_alt,
        v_neu,
        txid_current()
    );
    RETURN NULL;
END;
$$
"""

APPEND_ONLY_FUNCTION = """
CREATE FUNCTION mes_append_only() RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '% ist append-only: % nicht erlaubt', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$
"""


def _app_role() -> str:
    role = context.config.attributes.get("app_role") or os.environ.get("MES_DB_APP_ROLE", "mes_app")
    if not isinstance(role, str) or not _ROLE_NAME.fullmatch(role):
        raise ValueError(f"Ungültiger Rollenname für die Anwendung: {role!r}")
    return role


def _grant_app_role(role: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN
                RAISE WARNING 'Rolle % existiert nicht - keine Rechte vergeben', '{role}';
                RETURN;
            END IF;
            GRANT USAGE ON SCHEMA public TO {role};
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role};
            REVOKE ALL ON alembic_version FROM {role};
            REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON change_log FROM {role};
            REVOKE UPDATE, DELETE, TRUNCATE ON event FROM {role};
        END
        $$
        """
    )


def upgrade() -> None:
    op.create_table(
        "change_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "zeitpunkt", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("benutzer", sa.String(length=255), nullable=False),
        sa.Column("db_benutzer", sa.String(length=255), nullable=False),
        sa.Column("aktion", sa.String(length=8), nullable=False),
        sa.Column("tabelle", sa.String(length=64), nullable=False),
        sa.Column("datensatz_id", sa.Uuid(), nullable=False),
        sa.Column("alt", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("neu", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("transaktion_id", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "aktion IN ('INSERT', 'UPDATE', 'DELETE')", name=op.f("ck_change_log_aktion")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_log")),
    )
    op.create_index(
        "ix_change_log_datensatz", "change_log", ["tabelle", "datensatz_id"], unique=False
    )
    op.create_index(op.f("ix_change_log_zeitpunkt"), "change_log", ["zeitpunkt"], unique=False)
    op.create_table(
        "equipment",
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("typ", sa.String(length=16), nullable=False),
        sa.Column("kennung", sa.String(length=64), nullable=False),
        sa.Column("bezeichnung", sa.String(length=255), nullable=False),
        sa.Column("uns_pfad", sa.String(length=512), nullable=False),
        sa.Column("aktiv", sa.Boolean(), server_default=sa.text("true"), nullable=False),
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
        sa.CheckConstraint(
            "(typ = 'werk') = (parent_id IS NULL)", name=op.f("ck_equipment_werk_ist_wurzel")
        ),
        sa.CheckConstraint(
            "kennung ~ '^[a-z0-9][a-z0-9_-]*$'", name=op.f("ck_equipment_kennung_format")
        ),
        sa.CheckConstraint(
            "typ IN ('werk', 'bereich', 'linie', 'maschine')", name=op.f("ck_equipment_typ")
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["equipment.id"], name=op.f("fk_equipment_parent_id_equipment")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_equipment")),
        sa.UniqueConstraint("uns_pfad", name=op.f("uq_equipment_uns_pfad")),
    )
    op.create_index(op.f("ix_equipment_parent_id"), "equipment", ["parent_id"], unique=False)
    op.create_table(
        "material",
        sa.Column("nummer", sa.String(length=64), nullable=False),
        sa.Column("bezeichnung", sa.String(length=255), nullable=False),
        sa.Column("einheit", sa.String(length=16), nullable=False),
        sa.Column(
            "chargenpflichtig", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("aktiv", sa.Boolean(), server_default=sa.text("true"), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material")),
        sa.UniqueConstraint("nummer", name=op.f("uq_material_nummer")),
    )
    op.create_table(
        "personnel",
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("keycloak_sub", sa.String(length=255), nullable=True),
        sa.Column("rolle", sa.String(length=16), nullable=False),
        sa.Column(
            "qualifikationen", sa.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("aktiv", sa.Boolean(), server_default=sa.text("true"), nullable=False),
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
        sa.CheckConstraint(
            "rolle IN ('admin', 'planer', 'werker', 'qualitaet')", name=op.f("ck_personnel_rolle")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_personnel")),
        sa.UniqueConstraint("keycloak_sub", name=op.f("uq_personnel_keycloak_sub")),
    )
    op.create_table(
        "material_lot",
        sa.Column("material_id", sa.Uuid(), nullable=False),
        sa.Column("chargennr", sa.String(length=64), nullable=False),
        sa.Column("menge", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("verfall", sa.Date(), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('gesperrt', 'frei', 'verbraucht')", name=op.f("ck_material_lot_status")
        ),
        sa.CheckConstraint("menge >= 0", name=op.f("ck_material_lot_menge_nicht_negativ")),
        sa.ForeignKeyConstraint(
            ["material_id"], ["material.id"], name=op.f("fk_material_lot_material_id_material")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material_lot")),
        sa.UniqueConstraint(
            "material_id", "chargennr", name=op.f("uq_material_lot_material_id_chargennr")
        ),
    )
    op.create_table(
        "operations_definition",
        sa.Column("material_id", sa.Uuid(), nullable=False),
        sa.Column("version_nr", sa.Integer(), nullable=False),
        sa.Column("bezeichnung", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="entwurf", nullable=False),
        sa.Column("freigegeben_am", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('entwurf', 'freigegeben', 'archiviert')",
            name=op.f("ck_operations_definition_status"),
        ),
        sa.CheckConstraint(
            "version_nr >= 1", name=op.f("ck_operations_definition_version_nr_positiv")
        ),
        sa.ForeignKeyConstraint(
            ["material_id"],
            ["material.id"],
            name=op.f("fk_operations_definition_material_id_material"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operations_definition")),
        sa.UniqueConstraint(
            "material_id",
            "version_nr",
            name=op.f("uq_operations_definition_material_id_version_nr"),
        ),
    )
    op.create_index(
        "uq_operations_definition_freigegeben",
        "operations_definition",
        ["material_id"],
        unique=True,
        postgresql_where=sa.text("status = 'freigegeben'"),
    )
    op.create_table(
        "tag_value",
        sa.Column("equipment_id", sa.Uuid(), nullable=False),
        sa.Column("tag", sa.String(length=128), nullable=False),
        sa.Column("zeit", sa.DateTime(timezone=True), nullable=False),
        sa.Column("wert", sa.Double(), nullable=True),
        sa.Column("wert_text", sa.Text(), nullable=True),
        sa.Column("qualitaet", sa.String(length=16), nullable=False),
        sa.CheckConstraint(
            "qualitaet IN ('good', 'uncertain', 'bad')", name=op.f("ck_tag_value_qualitaet")
        ),
        sa.CheckConstraint(
            "wert IS NOT NULL OR wert_text IS NOT NULL", name=op.f("ck_tag_value_wert_vorhanden")
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"], name=op.f("fk_tag_value_equipment_id_equipment")
        ),
        sa.PrimaryKeyConstraint("equipment_id", "tag", "zeit", name=op.f("pk_tag_value")),
    )
    op.create_table(
        "job_order",
        sa.Column("erp_nr", sa.String(length=64), nullable=False),
        sa.Column("sollmenge", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("termin", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="angelegt", nullable=False),
        sa.Column("operations_definition_id", sa.Uuid(), nullable=False),
        sa.Column("equipment_id", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint(
            "status IN ('angelegt', 'freigegeben', 'laufend', 'unterbrochen', 'beendet', "
            "'abgebrochen')",
            name=op.f("ck_job_order_status"),
        ),
        sa.CheckConstraint("sollmenge > 0", name=op.f("ck_job_order_sollmenge_positiv")),
        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"], name=op.f("fk_job_order_equipment_id_equipment")
        ),
        sa.ForeignKeyConstraint(
            ["operations_definition_id"],
            ["operations_definition.id"],
            name=op.f("fk_job_order_operations_definition_id_operations_definition"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_order")),
        sa.UniqueConstraint("erp_nr", name=op.f("uq_job_order_erp_nr")),
    )
    op.create_index(op.f("ix_job_order_status"), "job_order", ["status"], unique=False)
    op.create_table(
        "segment",
        sa.Column("operations_definition_id", sa.Uuid(), nullable=False),
        sa.Column("reihenfolge", sa.Integer(), nullable=False),
        sa.Column("bezeichnung", sa.String(length=255), nullable=False),
        sa.Column("anweisung", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "sollparameter",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("quittierpflicht", sa.Boolean(), server_default=sa.text("false"), nullable=False),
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
        sa.CheckConstraint("reihenfolge >= 1", name=op.f("ck_segment_reihenfolge_positiv")),
        sa.ForeignKeyConstraint(
            ["operations_definition_id"],
            ["operations_definition.id"],
            name=op.f("fk_segment_operations_definition_id_operations_definition"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_segment")),
        sa.UniqueConstraint(
            "operations_definition_id",
            "reihenfolge",
            name=op.f("uq_segment_operations_definition_id_reihenfolge"),
        ),
    )
    op.create_table(
        "event",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "zeitstempel",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("typ", sa.String(length=128), nullable=False),
        sa.Column("equipment_id", sa.Uuid(), nullable=True),
        sa.Column("job_order_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["equipment_id"], ["equipment.id"], name=op.f("fk_event_equipment_id_equipment")
        ),
        sa.ForeignKeyConstraint(
            ["job_order_id"], ["job_order.id"], name=op.f("fk_event_job_order_id_job_order")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["personnel.id"], name=op.f("fk_event_user_id_personnel")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_event")),
    )
    op.create_index(op.f("ix_event_job_order_id"), "event", ["job_order_id"], unique=False)
    op.create_index(op.f("ix_event_zeitstempel"), "event", ["zeitstempel"], unique=False)
    op.create_table(
        "job_response",
        sa.Column("job_order_id", sa.Uuid(), nullable=False),
        sa.Column(
            "istmenge",
            sa.Numeric(precision=18, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "ausschuss",
            sa.Numeric(precision=18, scale=6),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ende", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("ausschuss >= 0", name=op.f("ck_job_response_ausschuss_nicht_negativ")),
        sa.CheckConstraint(
            "ende IS NULL OR ende >= start", name=op.f("ck_job_response_ende_nach_start")
        ),
        sa.CheckConstraint("istmenge >= 0", name=op.f("ck_job_response_istmenge_nicht_negativ")),
        sa.ForeignKeyConstraint(
            ["job_order_id"], ["job_order.id"], name=op.f("fk_job_response_job_order_id_job_order")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_response")),
    )
    op.create_index(
        op.f("ix_job_response_job_order_id"), "job_response", ["job_order_id"], unique=False
    )
    op.create_table(
        "lot_genealogy",
        sa.Column("parent_lot_id", sa.Uuid(), nullable=False),
        sa.Column("child_lot_id", sa.Uuid(), nullable=False),
        sa.Column("menge", sa.Numeric(precision=18, scale=6), nullable=False),
        sa.Column("auftrag_id", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint("menge >= 0", name=op.f("ck_lot_genealogy_menge_nicht_negativ")),
        sa.CheckConstraint(
            "parent_lot_id <> child_lot_id", name=op.f("ck_lot_genealogy_keine_selbstreferenz")
        ),
        sa.ForeignKeyConstraint(
            ["auftrag_id"], ["job_order.id"], name=op.f("fk_lot_genealogy_auftrag_id_job_order")
        ),
        sa.ForeignKeyConstraint(
            ["child_lot_id"],
            ["material_lot.id"],
            name=op.f("fk_lot_genealogy_child_lot_id_material_lot"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_lot_id"],
            ["material_lot.id"],
            name=op.f("fk_lot_genealogy_parent_lot_id_material_lot"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lot_genealogy")),
    )
    op.create_index(
        op.f("ix_lot_genealogy_auftrag_id"), "lot_genealogy", ["auftrag_id"], unique=False
    )
    op.create_index(
        op.f("ix_lot_genealogy_child_lot_id"), "lot_genealogy", ["child_lot_id"], unique=False
    )
    op.create_index(
        op.f("ix_lot_genealogy_parent_lot_id"), "lot_genealogy", ["parent_lot_id"], unique=False
    )
    op.create_table(
        "material_spec",
        sa.Column("operations_definition_id", sa.Uuid(), nullable=False),
        sa.Column("segment_id", sa.Uuid(), nullable=True),
        sa.Column("material_id", sa.Uuid(), nullable=False),
        sa.Column("rolle", sa.String(length=16), nullable=False),
        sa.Column("menge", sa.Numeric(precision=18, scale=6), nullable=False),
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
        sa.CheckConstraint(
            "rolle IN ('verbrauch', 'erzeugnis')", name=op.f("ck_material_spec_rolle")
        ),
        sa.CheckConstraint("menge >= 0", name=op.f("ck_material_spec_menge_nicht_negativ")),
        sa.ForeignKeyConstraint(
            ["material_id"], ["material.id"], name=op.f("fk_material_spec_material_id_material")
        ),
        sa.ForeignKeyConstraint(
            ["operations_definition_id"],
            ["operations_definition.id"],
            name=op.f("fk_material_spec_operations_definition_id_operations_definition"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["segment_id"],
            ["segment.id"],
            name=op.f("fk_material_spec_segment_id_segment"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material_spec")),
    )
    op.create_index(
        op.f("ix_material_spec_operations_definition_id"),
        "material_spec",
        ["operations_definition_id"],
        unique=False,
    )

    # Zeitreihe als Hypertable; eigene Default-Indizes aus, der Primärschlüssel genügt.
    op.execute(
        "SELECT create_hypertable('tag_value', by_range('zeit', INTERVAL '1 day'), "
        "create_default_indexes => false)"
    )

    # Änderungslog: Trigger auf allen Stamm- und Bewegungsdaten.
    op.execute(CHANGE_LOG_FUNCTION)
    for table in AUDITED_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_change_log AFTER INSERT OR UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION mes_change_log()"
        )

    # Append-only: auch der Tabellenbesitzer darf nicht ändern oder löschen.
    op.execute(APPEND_ONLY_FUNCTION)
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION mes_append_only()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_append_only_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION mes_append_only()"
        )

    _grant_app_role(_app_role())


def downgrade() -> None:
    for table in (
        "material_spec",
        "lot_genealogy",
        "job_response",
        "event",
        "segment",
        "job_order",
        "tag_value",
        "operations_definition",
        "material_lot",
        "personnel",
        "material",
        "equipment",
        "change_log",
    ):
        op.drop_table(table)
    op.execute("DROP FUNCTION mes_change_log()")
    op.execute("DROP FUNCTION mes_append_only()")
