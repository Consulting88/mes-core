<!--
SPDX-FileCopyrightText: 2026 Tedex
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Changelog

Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionen nach
[SemVer](https://semver.org/lang/de/).

## [Unreleased]

**Update von 0.3.0:** Datenbank sichern, dann das Backend anhalten (`docker compose stop backend`),
erst danach `docker compose up -d --build --wait`: Ein noch laufendes altes Backend könnte sonst
während der Migration buchen. Migration 0020 setzt gescheiterte ERP-Rückmeldungen, die schon
gebucht sein könnten, auf „Unklar“; bitte unter „ERP-Rückmeldungen“ prüfen. Offene Browserfenster
neu laden.

### Neu

- Werke, Bereiche, Linien und Maschinen per CSV anlegen, mit Vorlage und Vorschau je Zeile
  (`docs/anlagen-import.md`).
- Sicherung und Rücksicherung: `deploy/sicherung.sh` sichert die Datenbanken von MES und Keycloak
  samt Rollen im Betrieb und prüft sie, `deploy/ruecksicherung.sh` spielt sie zurück
  (`--probe` ohne Eingriff in den Bestand).
- MQTT über TLS für Backend (`MES_MQTT_TLS`, `MES_MQTT_CA_DATEI`) und Edge-Konnektor
  (`MES_EDGE_MQTT_TLS`, `MES_EDGE_MQTT_CA_FILE`).
- HTTPS für den Betrieb im Netz: `docker-compose.https.yml` setzt Caddy vor Oberfläche, API und
  Keycloak, startet Keycloak im Produktivmodus und schließt die HTTP-Ports.
  `docker-compose.mqtt-tls.yml` ergänzt MQTT über TLS auf Port 8883. Bestehende Installationen
  stellt `keycloak/adressen-setzen.sh` um.
- Betriebsanleitung `docs/betrieb.md` und `docs/mqtt.md`.

### Geändert

- Anfragen über 10 MB lehnt das Backend mit 413 ab (`MES_ANFRAGE_MAX_BYTES`).
- Plugins: Eigene ERP-Adapter setzen statt `senden` jetzt `suchen` und `buchen` um. Eigene
  API-Clients, die signieren, senden zusätzlich `X-MES-Signatur-Nachweis` und
  `X-MES-Signatur-Anforderung` (ADR 0002).

### Behoben

- ERP-Rückmeldungen werden nach Zeitüberschreitung, Gateway-Fehler, unlesbarer Antwort oder Absturz
  nicht mehr doppelt in SAP gebucht. Ist der Ausgang unklar, sucht MES Core nur noch den Beleg;
  bleibt er aus, entscheidet die Planung (`MES_ERP_UNKLAR_WARTEZEIT_S`, Migration 0020).
- Elektronische Signatur: Jede Unterschrift braucht eine eigene Passworteingabe und gilt einmal, für
  genau diese Anfrage. Bisher genügte jede Anmeldung der letzten 120 Sekunden, auch mehrfach
  (Migration 0021). Externe Identity Provider und Step-up sind dafür nicht unterstützt.
- CSV-Importe über 1 MB scheiterten am Webserver der Oberfläche. Excel-Arbeitsmappen und beschädigte
  CSV-Dateien meldet der Auftragsimport verständlich statt mit einem Serverfehler.

## [0.3.0] – 2026-12-20

Qualitätsmanagement, Abweichungen, Instandhaltung, Leitstand und SAP-Adapter; dazu Korrekturen an
Buchungen, Chargenfreigabe und Event-Zustellung.

**Update von 0.2.0:** vorher die Datenbank sichern, dann im Ordner `deploy` nach `git pull`
`docker compose up -d --build --wait`. Die Migrationen 0012 bis 0019 und die neue
TimescaleDB-Version laufen dabei mit. Neue Einträge in `.env.example` sind optional.

### Neu

- Instandhaltung: neue Rolle `instandhaltung` (Demo-Benutzer `demo-instandhaltung`) und Bereich
  „Instandhaltung“. Wartungspläne je Linie/Maschine nach Tagen, Betriebsstunden (Laufzeit wie in
  der OEE) oder gebuchter Menge mit Vorwarnung; Fälligkeit ok / bald fällig / fällig / überfällig,
  Dringendes zuerst; Wartung quittieren mit Kommentar, Historie (Migration 0016). Störmeldungen
  `STM-<Jahr>-<n>`: gemeldet am Terminal oder in der Instandhaltung (mit offenem Stillstand und
  aktivem Auftrag der Linie verknüpft), angenommen und mit Maßnahme behoben (Migration 0017). Am
  Werkerterminal zeigt eine Leiste fällige Wartungen und offene Störungen der Linie. API
  `/api/v1/wartungsplaene`, `/api/v1/stoermeldungen`, Rechte `wartung.planen`,
  `wartung.durchfuehren`, `stoerung.melden` (Werker, Planer, Instandhaltung),
  `stoerung.bearbeiten`; Events `wartung.durchgefuehrt`, `stoerung.gemeldet`, `.angenommen`,
  `.behoben`. Bestehende Keycloak-Realms bekommen die Rolle über `demo-users.sh` bzw. von Hand.
- Leitstand (Feinplanung): Seite „Leitstand“ für die Planung mit einer Spalte je Linie und den
  Aufträgen ohne Linie; Aufträge per Drag & Drop (Maus, Touch, Tastatur) oder Pfeiltasten
  einplanen, umsortieren, zwischen Linien verschieben und ausplanen. Vorwärtsterminierung in
  Schichtzeiten aus Restmenge und Ideal-Leistung der Rezeptur, ab jetzt bzw. nach dem laufenden
  Auftrag; Termin gefährdet, wenn das geplante Ende nach dem Termin liegt. API
  `/api/v1/leitstand` (Recht `auftrag.planen` zum Ändern), Events `auftrag.eingeplant` und
  `auftrag.ausgeplant`, Migration 0015 (`job_order.reihenfolge`).
- Plugin-API: `CORE_VERSION` nennt die Version des Cores (z. B. für den IQ-Bericht eines Plugins).
- Qualitätsmanagement: Prüfpläne je Material für Wareneingang und Fertigung (optional alle n
  Einheiten), Prüfmerkmale quantitativ (Grenzen, Stichprobe) oder attributiv; Recht
  `pruefplan.pflegen` (Qualität, Admin), Bereich „Qualität“ in der Oberfläche.
- Qualitätsmanagement: Prüfungen erfassen – Wareneingang je Charge, Fertigung je Auftrag nach
  Intervall – mit Einzelwerten bzw. fehlerhaften Teilen; Bewertung i. O./n. i. O., n. i. O. nur
  mit Kommentar. Merkmale und Grenzen werden zum Prüfzeitpunkt festgehalten (append-only,
  Migration 0013). Idempotent über eine Client-ID. Recht `pruefung.erfassen` (Werker, Qualität,
  Admin).
- Freigabe nach Prüfung: Mit aktivem Prüfplan geht eine Charge erst nach den fälligen Prüfungen
  frei; nach n. i. O. nur als Sonderfreigabe (`sonderfreigabe` im Status-Aufruf, im Event
  vermerkt). Ein n. i. O.-Ergebnis sperrt eine freie Charge.
- Regelkarte (I-MR) je quantitativem Merkmal über die letzten Prüfungen mit Eingriffsgrenzen,
  Regeln nach Western Electric und Cp/Cpk (`GET /api/v1/regelkarte`); Liste aller Prüfungen
  (`GET /api/v1/pruefungen`).
- Oberfläche: Prüfung am Werkerterminal (fällige Prüfungen hervorgehoben), Prüfstand und
  Sonderfreigabe in den Chargen, Reiter „Prüfungen“ und „Regelkarte“ unter Qualität.
- Demo: Prüfplan Wareneingang Paprika (eine Charge n. i. O. gesperrt), Inprozesskontrolle der
  Baugruppe alle 50 Stk mit 7 Tagen Prüfverlauf für die Regelkarte.
- Abweichungsmanagement: Abweichungen melden (Werkerterminal, Chargen, Qualität), von der Qualität
  klassifizieren (gering, bedeutend, kritisch) und mit Ursache und Maßnahme abschließen; danach
  unveränderlich. Nummer `ABW-<Jahr>-<n>`, Änderungslog, Events `abweichung.gemeldet`,
  `.bewertet`, `.abgeschlossen` (Migration 0014). Automatisch angelegt nach einer Prüfung n. i. O.
  und nach einer Schrittquittung außerhalb der Toleranz, mit den abweichenden Werten. API
  `/api/v1/abweichungen`, Rechte `abweichung.melden` (Werker, Planer, Qualität) und
  `abweichung.bearbeiten` (Qualität, Admin), Reiter „Abweichungen“ unter Qualität.
- ERP-Adapter `sap`: SAP S/4HANA über OData v2 – freigegebene Fertigungsaufträge abrufen
  (je Werk, mit Blättern, Linie über den Arbeitsplatz des ersten Vorgangs), Mengen und Abschluss
  als Zeitrückmeldung, Chargenverbrauch als Materialbeleg; CSRF-Token, Basic Auth, Mandant,
  Idempotenz über den Belegtext. Einrichtung: [docs/erp-sap.md](docs/erp-sap.md). Gegen ein
  echtes S/4HANA noch nicht erprobt.
- Plugin-API: `ausfuehrung_lesen` (jetzt `format` 2) enthält auch die Qualitätsdaten eines
  Auftrags: Prüfungen, fehlende Prüfungen, Abweichungen, Störmeldungen und alle verarbeiteten
  Chargen mit Status und offenen Abweichungen. `betroffene_auftraege` nennt die Aufträge, deren
  Daten ein Event ändern kann; `Plugin.sessionmaker` gibt `on_event` Datenbankzugriff.

### Geändert

- Abhängigkeiten aktualisiert: TimescaleDB 2.32.2 (vorher 2.17.2), Keycloak 26.8.2, Mosquitto
  2.0.23, nginx 1.31, Python- und Frontend-Pakete innerhalb ihrer
  Major-Versionen, GitHub Actions. Der neue Compose-Dienst `db-update` zieht die
  TimescaleDB-Erweiterung vor den Migrationen in jeder Datenbank auf die Version des Images nach –
  bestehende Installationen brauchen dafür keinen Handgriff.
- Werkerterminal: freigegebene Aufträge erscheinen in der Reihenfolge des Leitstands, danach nach
  Termin. Ein ERP-Import überschreibt die Linie eines im Leitstand eingeplanten Auftrags nicht mehr.
- Freigabe einer Charge nur ohne offene Abweichung zur Charge oder zum Auftrag, der sie erzeugt
  hat – auch eine Sonderfreigabe nach n. i. O. erst nach Abschluss der Abweichung. Chargen zeigen
  die Zahl offener Abweichungen (`offene_abweichungen`).
- SAP-Rückmeldungen (auch im Mock) enthalten Vorgang und Folge (`OrderOperation`, `Sequence`),
  wie es die Zeitrückmeldung in S/4HANA verlangt.
- Eine Erzeugnis-Charge lässt sich erst freigeben, wenn ihr Auftrag beendet oder abgebrochen ist.
  Vorher konnte sie ohne die noch ausstehenden Prüfungen frei werden und blieb es.
- Ist eine verarbeitete Charge (über alle Stufen) gesperrt oder hat sie offene Abweichungen, geht
  die Freigabe nur als Sonderfreigabe; die betroffenen Chargen stehen im Event (`vorstufen`).

### Behoben

- Werkerterminal: Vorbelegte Mengen und Sollwerte ab 1000 wurden um den Faktor 1000 zu klein
  gebucht („2.000“ als 2). Eingabefelder zeigen jetzt keine Tausenderpunkte mehr; mehrdeutige
  Eingaben wie „2.000“ werden überall abgelehnt statt umgedeutet. **Bestehende Buchungen ab 1000
  bitte prüfen**, sie werden nicht automatisch korrigiert.
- Werkerterminal: Ohne Netz wartete eine Buchung unsichtbar und ging nach der Wiederverbindung
  zusätzlich zur neu eingegebenen durch. Sie schlägt jetzt sofort mit einer Meldung fehl; eine
  Leiste zeigt die fehlende Verbindung.
- Auftragsabbruch nach dem Start beendet den offenen Stillstand und die Laufzeit. Vorher zählte
  die Linie in der OEE weiter als belegt, und der nächste Auftrag ließ sich nicht unterbrechen.
  Migration 0019 schließt die Zeiten bereits abgebrochener Aufträge zum Zeitpunkt des Abbruchs.
  Ans ERP geht beim Abbruch weiterhin keine Endrückmeldung.
- Plugins (`on_event`) und MQTT verloren das Event einer Buchung, wenn eine später begonnene vor
  ihr fertig war, etwa bei einem Rückruf über viele Chargen. Die Zustellung wartet jetzt auf noch
  laufende Transaktionen; zurückgerollte Nummern halten sie nicht auf.
- Eine Signatur ging ohne Meldung verloren, wenn die Sitzung während des Dialogs erneuert wurde
  oder ablief. Plugin-Seiten werden beim Erneuern der Sitzung nicht mehr neu geladen, Eingaben
  bleiben stehen. Ein von Hand geschlossenes Anmeldefenster beendet das Warten im Dialog.
- Freigabe und Plugin-Daten lesen nur noch die verwandten Chargen statt der ganzen Genealogie.

## [0.2.0] – 2026-11-01

Plugin-API für Erweiterungen mit eigenen Tabellen, Signaturpflicht und eigenen Seiten
(Grundlage für das Compliance-Modul, ADR 0002). Datenbank: Core-Migrationen unverändert.

### Neu

- Plugins können eigene Tabellen mitbringen: eigene Alembic-Kette je Plugin, die der Dienst
  `migrate` mit ausführt; Helfer für die Rechte der App-Rolle und den Änderungslog (ADR 0002).
- Signaturpflicht: Plugins können für einen Schreibvorgang eine elektronische Signatur
  verlangen (HTTP 428). Die Oberfläche fragt sie mit erneuter Keycloak-Anmeldung ab und
  wiederholt die Anfrage; Beispiel-Plugin `signatur_freigabe` für Rezeptur-Freigaben.
- Recht `audit_trail.lesen` (Qualität, Admin) und lesender Zugriff auf den Änderungslog für
  Plugins (`aenderungslog_lesen` mit Filtern und Seiten) – Grundlage für einen Audit Trail.
- Plugins dürfen in `before_write` in eigene Tabellen schreiben, atomar mit der Änderung
  (z. B. Signaturen); Filter `transaktion_id` für den Änderungslog.
- Plugin-API: `ausfuehrung_lesen` (Ausführung eines Auftrags als JSON, z. B. für einen
  Chargenbericht) und `aktuelle_signatur` (Signaturpflicht in eigenen Plugin-Routen).
- Plugin-Seiten: Plugins bringen eigene Seiten als ES-Modul mit, die im Menü erscheinen
  (`/erweiterung/<plugin>/<seite>`); Beispiel „Ausschussbegründungen“ von `pflichtkommentar`.
  Sie können Dateien der API mit dem Sitzungstoken herunterladen (z. B. CSV-Exporte).
- Entwurf eines Contributor License Agreement (CLA) mit Prüf-Workflow; externe Beiträge bleiben
  bis zur juristischen Prüfung geschlossen.

### Behoben

- Demodaten: Stillstände in der verkürzten letzten Schichtstunde endeten teils nach der Schicht.

## [0.1.0] – 2026-10-30

Erste Version: der MVP-Scope v1 komplett, lauffähig per Docker Compose.

### Neu

- **Stammdaten**: Materialien, Rezepturen bzw. Arbeitspläne (versioniert, Entwurf → Freigabe)
  mit Sollparametern und Stückliste, Equipment-Hierarchie Werk > Bereich > Linie > Maschine
  (= MQTT-Topics), Personal; Admin-Oberfläche.
- **Anmeldung und Rollen** über Keycloak (OIDC): Admin, Planer, Werker, Qualität, ERP-Import.
- **Auftragsimport** per CSV und REST, SAP-OData-Quelle als Mock, mit Vorschau und Importlog.
- **Werkerterminal** (PWA): Auftrag starten, unterbrechen, fortsetzen, beenden; Schritte mit
  Sollwertprüfung quittieren; Istwerte von der Waage übernehmen; Gut- und Ausschussmenge buchen;
  Stillstandsgründe.
- **Edge-Konnektor**: Treiber für OPC UA, Modbus TCP, RS-232, Waagen Mettler SICS und
  Sartorius SBI, Simulator; Store-and-forward-Puffer, Veröffentlichung nach MQTT; im Backend
  Speicherung als TimescaleDB-Hypertable.
- **Chargen und Genealogie**: Wareneingang, Freigabe/Sperre, Verbrauch am Terminal,
  Erzeugnis-Charge je Auftrag, Rückverfolgung vorwärts und rückwärts, Rückruf-Ansicht.
- **OEE** je Linie und Schicht (Verfügbarkeit × Leistung × Qualität) mit Schichtmodell,
  Stillstands-Pareto und Dashboard.
- **ERP-Rückmeldung** von Mengen, Zeiten und Verbrauch über eine Outbox mit Wiederholung,
  Backoff und Reihenfolge je Auftrag; Oberfläche zum Prüfen und erneuten Senden.
- **Änderungslog** append-only (wer, wann, alt, neu) für Stamm- und Bewegungsdaten.
- **Plugin-Schnittstelle** mit den Hooks `before_write`, `after_write`, `on_event`,
  `register_routes` (ADR 0002) und dem Beispiel-Plugin `pflichtkommentar`.
- **Demo** mit einem Befehl (`deploy/demo.sh`): Misch- und Montagelinie, Aufträge in allen
  Status, 7 Tage Produktionsverlauf; Ablauf in [docs/demo.md](docs/demo.md).
- Oberfläche auf Deutsch, Englisch vorbereitet; CI mit Lint, Typprüfung, Tests, REUSE und
  Ende-zu-Ende-Tests gegen den kompletten Stack.

[Unreleased]: https://github.com/Consulting88/mes-core/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Consulting88/mes-core/releases/tag/v0.3.0
[0.2.0]: https://github.com/Consulting88/mes-core/releases/tag/v0.2.0
[0.1.0]: https://github.com/Consulting88/mes-core/releases/tag/v0.1.0
