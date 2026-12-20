<!--
SPDX-FileCopyrightText: 2026 Tedex
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Anlagen aus CSV importieren

Werke, Bereiche, Linien und Maschinen lassen sich als Liste anlegen: **Stammdaten › Anlagen ›
CSV importieren** (Recht `stammdaten.pflegen`, wie bei der Einzelanlage). Im Dialog gibt es eine
Vorlage mit Beispielzeilen.

| Spalte         | Inhalt                                                                         |
|----------------|--------------------------------------------------------------------------------|
| `Ebene`        | `Werk`, `Bereich`, `Linie` oder `Maschine`                                     |
| `Kennung`      | Kleinbuchstaben, Ziffern, `-` und `_`, höchstens 64 Zeichen; später unveränderlich |
| `Bezeichnung`  | Anzeigename, höchstens 255 Zeichen                                             |
| `Übergeordnet` | Kennung oder ganzer Pfad der Einheit darüber, z. B. `werk1/mischerei`; leer beim Werk |

```csv
Ebene;Kennung;Bezeichnung;Übergeordnet
Maschine;mischer1;Mischer 1;werk1/mischerei/linie1
Linie;linie1;Mischlinie 1;mischerei
Bereich;mischerei;Mischerei;werk1
Werk;werk1;Werk Süd;
```

- **Reihenfolge** der Zeilen und Spalten ist egal. Die übergeordnete Einheit darf schon vorhanden
  sein oder in derselben Datei stehen. Kommt eine Kennung mehrfach vor, ist der ganze Pfad nötig.
- **Datei**: Semikolon oder Komma, UTF-8 oder Windows-1252, höchstens 5 MB und 10 000 Zeilen
  (`MES_IMPORT_MAX_BYTES`, `MES_IMPORT_MAX_ZEILEN`, gemeinsam mit dem Auftragsimport).
- **Vorschau** je Zeile: *neu*, *unverändert* (schon vorhanden), *übersprungen* (vorhanden, aber mit
  anderer Bezeichnung oder deaktiviert) oder *Fehler* mit Grund.
- **Übernahme**: Wie beim Auftragsimport werden die fehlerfreien Zeilen angelegt und die übrigen
  gemeldet. Was unter einer fehlerhaften Zeile hängt, wird ebenfalls nicht angelegt. Die Daten
  werden dabei neu geprüft. Lehnt ein Plugin ab oder legt jemand gleichzeitig dieselbe Anlage an,
  bleibt alles beim Alten.
- **Vorhandenes** wird nie geändert oder gelöscht; dieselbe Datei kann mehrfach importiert werden.
  Umbenennen und Deaktivieren geht einzeln über „Bearbeiten“.

Idealleistungen stehen nicht in dieser Liste: Sie gehören zur Rezeptur, nicht zur Anlage.

Schnittstelle: `POST /api/v1/equipment/import/csv?probelauf=true` (Formularfeld `datei`), Vorlage
unter `GET /api/v1/equipment/import/vorlage`.
