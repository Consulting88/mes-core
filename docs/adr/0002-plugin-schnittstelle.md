# ADR 0002 – Plugin-Schnittstelle

- **Status:** angenommen
- **Datum:** 2026-10-30

## Kontext

Das proprietäre Compliance-Modul (Audit Trail, E-Signatur, eBR, Review by Exception) soll an den
AGPL-Core andocken, ohne Core-Code zu ändern. Die Architekturregeln verlangen die Hooks
`before_write`, `after_write`, `on_event` und `register_routes`. Dafür gibt es schon drei Bausteine:
Jede Schreiboperation läuft durch die Unit of Work `write()`, jede Zustandsänderung erzeugt in
derselben Transaktion ein Domain-Event (Tabelle `event`, fortlaufende `nr`), und der Trigger am
Änderungslog `change_log` hält alt und neu je Transaktion fest.

## Entscheidung

**API.** Plugins importieren nur `app.plugins.api`: die Basisklasse `Plugin` (Attribute `name`,
`version`, `beschreibung`, `event_typen`), die Kontexte `SchreibKontext` und `NachSchreibKontext`,
`EventDaten`, `Aenderung`, `PluginAbgelehnt` sowie `berechtigung(Permission)` für Routen. Ein
Plugin überschreibt nur die Hooks, die es braucht; die übrigen ruft der Core nie auf. Ein
Import-Linter-Vertrag hält die Beispiel-Plugins auf diese Fassade.

**Laden.** Geladen wird beim Start, zuerst aus `MES_PLUGINS` (JSON-Liste `modul:objekt`; das Objekt
ist eine Klasse, eine Fabrikfunktion oder eine Instanz), danach aus der Entry-Point-Gruppe
`mes_core.plugins` (abschaltbar mit `MES_PLUGINS_ENTRY_POINTS=false`). Das Compliance-Modul wird
also einfach als Paket mit Entry Point installiert. Ist ein Plugin fehlerhaft konfiguriert, startet
das Backend nicht (fail fast); ein doppelter Name wird ebenfalls abgelehnt.

**Semantik der Hooks.**

| Hook | Zeitpunkt | Garantie | Fehler |
|---|---|---|---|
| `before_write` | in `write()`, nach dem letzten Flush, vor dem Commit | jede Transaktion über `write()` | `PluginAbgelehnt` → Rollback, HTTP 422 („Abgelehnt von Plugin …“, optional mit Feld); jede andere Exception → Rollback, 500 |
| `after_write` | nach dem Commit | höchstens einmal, im selben Request | wird geloggt, der Schreibvorgang bleibt gültig |
| `on_event` | eigene Hintergrundschleife je Plugin | mindestens einmal, in `nr`-Reihenfolge | Cursor bleibt stehen, Backoff 10 s … 1 h, Fehler im Cursor sichtbar |
| `register_routes` | beim Start | Router unter `/api/v1/plugins/<name>` | – |

`before_write` sieht die neuen Events der Transaktion und, nur bei Bedarf, die Änderungen aus
`change_log` (`transaktion_id = txid_current()`) mit alt und neu. Das ist genau die Grundlage für
einen Audit Trail mit Begründung oder Signatur. Core-Tabellen liest das Plugin über die Session
im Kontext nur; in **eigene** Tabellen (eigene Migrationskette, siehe „Tabellen“) darf es dort
schreiben – in derselben Transaktion, also atomar mit der Änderung: lehnt ein späteres Plugin ab
oder scheitert der Commit, ist auch der Eintrag des Plugins weg (z. B. eine Signatur).

`on_event` arbeitet wie die MQTT-Weiterleitung: Jedes Plugin hat eine Zeile in `plugin_cursor`
(Migration 0011), die mit `FOR UPDATE SKIP LOCKED` gesperrt wird, sodass bei mehreren
Backend-Instanzen nur eine zustellt. Ein neues Plugin beginnt beim dann aktuellen Event-Stand,
Historie wird nicht nachgespielt. Scheitert ein Event, wartet nur dieses Plugin; der Core und die
anderen Plugins laufen weiter. Ein dauerhaft scheiterndes Event blockiert sein Plugin, bis die
Ursache behoben ist. Übersprungen wird bewusst nicht, weil sonst Audit-Einträge verloren gingen.

**Tabellen.** Ein Plugin mit eigenen Tabellen nennt in `migrationen` den Ordner einer eigenen
Alembic-Kette (erste Revision mit `down_revision = None`). Die Umgebung stellt der Core
(`app.plugins.migrationsumgebung`), der Stand liegt in `alembic_version_<name>`, getrennt von
der Core-Kette. Der Dienst `migrate` führt nach den Core-Migrationen die Ketten aller geladenen
Plugins aus (`scripts.plugin_migrationen`, gleiche `MES_PLUGINS` wie das Backend). Helfer aus
der Plugin-API: `rechte_vergeben` (Rechte der App-Rolle, z. B. nur `SELECT`/`INSERT` für
append-only) und `aenderungslog` (Trigger auf den Änderungslog). Plugin-Tabellen tragen das
Plugin im Namen, Core-Tabellen ändern sie nicht.

**Signaturpflicht.** Verlangt ein Plugin für einen Schreibvorgang eine elektronische Signatur,
wirft es in `before_write` `SignaturErforderlich(bedeutung, hinweis)`; die API antwortet mit
HTTP 428 und nennt im Problem-JSON (`signatur`) Bedeutung, Hinweis und die ID einer einmaligen
**Signaturanforderung**. Das Frontend zeigt einen Dialog, lässt den Unterzeichner sich im
Keycloak-Popup neu anmelden (`prompt=login`, `max_age=0`, `nonce` = ID der Anforderung, eigener
`UserManager` im Speicher) und wiederholt dieselbe Anfrage mit diesen Headern:

| Header | Inhalt |
|---|---|
| `X-MES-Signatur` | Access-Token der neuen Anmeldung (Unterzeichner, Rollen) |
| `X-MES-Signatur-Nachweis` | ID-Token derselben Anmeldung (bestätigt die `nonce`) |
| `X-MES-Signatur-Anforderung` | ID der Anforderung |
| `X-MES-Signatur-Bedeutung`, `X-MES-Signatur-Kommentar` | URL-kodiert |

Der Core nimmt die Signatur nur an, wenn der Unterzeichner für genau diese Unterschrift sein
Passwort eingegeben hat, sonst antwortet er mit 403:

- Die Anforderung (Tabelle `signatur_anforderung`, Migration 0021) gehört zum Ausführenden, zur
  Bedeutung und zur Anfrage: Hash über Methode, Pfad, Parameter, `If-Match` und Inhalt, Formulare
  feldweise.
- Das ID-Token trägt ihre ID als `nonce`. Die Anmeldung hat also nach der Ausgabe und für diese
  Anforderung begonnen; das gilt ohne Vergleich zweier Uhren.
- `acr` ist `1`. Keycloak liefert `0`, wenn die Anmeldung ohne Eingabe über die laufende Sitzung
  lief. Nur so fällt auf, wer sich vor einer Sekunde normal angemeldet hat. Fehlt `acr` oder ist
  es unbekannt, wird abgelehnt; der Client braucht also den Scope `acr` (Keycloak-Standard).
- **Nicht unterstützt** sind Signaturen über einen externen Identity Provider und Anmeldeflüsse mit
  Stufen (Step-up, LoA-Bedingung): Dort meldet Keycloak `1` auch ohne neue Passworteingabe. Wer das
  nutzt, darf die Signatur nicht einsetzen, bis es dafür einen eigenen Client mit festem
  Passwortformular gibt.
- `auth_time` liegt nach der Ausstellung des Sitzungstokens (gleiche Uhr) und nach der Ausgabe der
  Anforderung, Letzteres mit `MES_OIDC_LEEWAY_S` (30 s) Toleranz zwischen den Uhren. Höchstalter: `MES_SIGNATUR_MAX_ALTER_S` (120 s).
- Anforderung und Anmeldung (`sub`, `auth_time`) gelten je einmal. Ohne die zweite Bedingung ließe
  sich ein still geholtes ID-Token an die Passworteingabe einer anderen Unterschrift hängen.

Eingelöst wird **vor** der Änderung in einer eigenen Transaktion mit Zeilensperre und nicht
zurückgenommen. Von gleichzeitigen Versuchen erreicht so nur einer die Änderung, auch in
Plugin-Routen mit eigener Transaktion, die der Core nicht sieht. Scheitert die Änderung fachlich,
ist die Unterschrift verbraucht; der nächste Versuch bekommt eine neue Anforderung. Eine
Signatur ohne Änderung ist harmlos, zwei Änderungen mit einer Signatur wären es nicht.

Eine Anforderung gilt `MES_SIGNATUR_ANFORDERUNG_GUELTIG_S` (Standard 900 s: Zeit für den Kommentar
und eine zweite Person). Ist sie abgelaufen, zählt die Anfrage als nicht unterschrieben und das
Plugin verlangt die Signatur erneut. Einen Tag nach der Ausgabe werden Anforderungen gelöscht.

Das Plugin bekommt die Signatur als `ctx.signatur`. Der Unterzeichner darf ein anderer Benutzer
sein (Vier-Augen-Prinzip); was gilt und wie die Signatur gespeichert wird, entscheidet das Plugin.
Beispiel: `app.plugins.beispiele.signatur_freigabe` (Rezeptur-Freigabe, in der CI aktiv).

**Seiten.** Ein Plugin kann eigene Seiten in die Oberfläche bringen: `oberflaeche` nennt ein
fertiges ES-Modul, `seiten` die Seiten (`PluginSeite`: Pfad, Titel je Sprache, nötiges Recht).
`GET /api/v1/plugins` liefert je Plugin die Skript-URL und die Seiten, die der Benutzer sehen
darf; das Menü zeigt sie, die Route ist `/erweiterung/<plugin>/<seite>`. Der Core lädt das
Modul zur Laufzeit (`…/<plugin>/oberflaeche.js`, ohne Anmeldung, weil es nur Code ist) und ruft
`mount(element, kontext)`; die Rückgabe räumt beim Verlassen auf. `kontext` enthält Seite,
Sprache, Benutzer, die Basis-URL der Plugin-Routen, `herunterladen` (Dateien mit Token) und
`api` (Token und Signaturpflicht
inklusive). Das Modul bringt sein Framework selbst mit, gemeinsame Abhängigkeiten mit dem
Core-Frontend gibt es nicht. Beispiel: „Ausschussbegründungen“ von `pflichtkommentar`.

**Änderungslog.** Plugins lesen den Änderungslog über `aenderungslog_lesen(sessionmaker,
LogFilter(...), limit=, offset=)` (Tabelle, Datensatz, Benutzer, Zeitraum; neueste zuerst) statt
über die Core-Tabelle; `AUDIT_TABELLEN` nennt die protokollierten Tabellen. Einsehen darf ihn,
wer `audit_trail.lesen` hat (Qualität, Admin).

**Ausführungsdaten.** `ausfuehrung_lesen(session, auftrag_id)` liefert die Ausführung eines
Auftrags als JSON-fähiges Wörterbuch (Feld `format` für die Version der Struktur): Auftrag,
Material, Rezeptur, Linie, Schritte mit Soll und Quittung (Istwerte, Herkunft, Abweichung),
Mengenbuchungen, Chargenverbrauch, Erzeugnis-Charge und Stillstände – Grundlage z. B. für einen
elektronischen Chargenbericht. In `before_write` mit `ctx.session` aufgerufen, sieht es den
Stand der laufenden Transaktion. Eigene Routen verlangen eine Signatur mit
`aktuelle_signatur()` und `SignaturErforderlich` wie die Schreib-Hooks.

Ab `format` 2 gehören die Qualitätsdaten dazu: Fertigungsprüfungen mit Merkmalen und Grenzen,
fehlende Prüfungen, Abweichungen zum Auftrag und seiner Erzeugnis-Charge, Störmeldungen sowie alle
verarbeiteten Chargen über alle Stufen mit Status, Verfall und offenen Abweichungen. Sie ändern
sich auch nach dem Auftragsende. `betroffene_auftraege(session, event)` nennt die Aufträge, deren
Daten ein Event ändern kann – bei einem Rückruf auch alle Folgeaufträge. In `on_event` liest und
schreibt ein Plugin über `self.sessionmaker`, den der Core beim Start setzt.

**Rechte.** Plugin-Routen prüfen vorhandene Permissions über `berechtigung(...)`; eigene Rollen oder
Permissions definieren Plugins nicht.

**Einsicht.** `GET /api/v1/plugins` (Recht `lesen`) liefert je Plugin Version, Hooks, Event-Typen,
das Routen-Präfix und den Cursor-Stand (Rückstand, Versuche, letzter Fehler). Die UI-Seite
„Plugins“ ist für Administratoren sichtbar.

**Beispiel.** `app.plugins.beispiele.pflichtkommentar` nutzt alle vier Hooks: Ausschuss über einer
Schwelle braucht einen Kommentar (`before_write`), es zählt die geprüften Buchungen
(`after_write`), sammelt die letzten Begründungen (`on_event`) und zeigt sie unter
`/api/v1/plugins/pflichtkommentar/ausschuss`. Im Compose-Stack ist es standardmäßig aktiv.

## Nicht Teil dieser Entscheidung

- Sandbox oder Isolation: Plugins laufen im Backend-Prozess und gelten als vertrauenswürdig.
- Hot-Reload, Installation zur Laufzeit, Marketplace oder Signaturprüfung von Paketen.
- Felder oder Bausteine von Plugins in bestehenden Core-Seiten; Theming; Sandbox für
  Plugin-Seiten (sie gelten wie das Backend-Plugin als vertrauenswürdig).
- Speicherung und Regeln der E-Signatur, eBR und Review by Exception gehören zum Compliance-Modul.

## Konsequenzen

- Schreibwege außerhalb von `write()` umgehen `before_write` und `after_write`. Dazu zählen die
  Skripte für Demodaten und Zeitreihen sowie die Messwert-Bridge. `on_event` erreicht dagegen
  alles, was ein Event erzeugt.
- `after_write` ist nicht zuverlässig, weil ein Absturz zwischen Commit und Hook ihn verliert. Wer
  Vollständigkeit braucht (Audit), nimmt `on_event`.
- Die Payload von `menge.gebucht` enthält jetzt auch den Kommentar.
