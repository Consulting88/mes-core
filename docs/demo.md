<!--
SPDX-FileCopyrightText: 2026 Tedex
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# Demo

Vorbereiten im Ordner `deploy` mit `sh demo.sh` (zurücksetzen: `sh demo.sh --neu`, löscht alle
Daten des Stacks). Frontend: <http://localhost:8080>, Passwort aller Demo-Benutzer:
`DEMO_PASSWORD` aus `deploy/.env`. Die Daten legt `backend/scripts/demo_daten.py` an, die
Maschinenwerte simuliert der Edge-Konnektor nach `edge/config.demo.yaml`.

## Was die Demodaten enthalten

| Linie | Auftrag | Status | Zum Zeigen |
|---|---|---|---|
| Mischlinie 1 | 4500123987 | freigegeben | Live am Terminal mit Waage – bleibt für die Vorführung frei |
| Mischlinie 2 | 4500123986 | beendet | Chargenverbrauch Paprika/Salz/Öl → Mischungs-Charge (Rückverfolgung) |
| Mischlinie 2 | 4500123988 | unterbrochen | Stillstand „Material“ mit Kommentar |
| Montagelinie A | 4500124001 | laufend | Schritt 3 offen, Ausschuss mit Kommentar, Prüfung fällig |
| Montagelinie A | 4500124002 | angelegt | Freigabe durch die Planung |
| Mischlinie 1 | 4500123989 | freigegeben | Leitstand: zweiter in der Warteschlange |
| Montagelinie A | 4500124003 | angelegt | Leitstand: Termin gefährdet |
| – | 4500123990 | angelegt | Leitstand: noch ohne Linie |
| beide | VERLAUF-… | beendet | 7 Tage Schichten für OEE und Stillstands-Pareto, Prüfungen der Baugruppe |

Außerdem: Rezeptur „Gewürzmischung Paprika edelsüß“ in Version 1 (freigegeben) und 2 (Entwurf),
drei freigegebene Rohstoff-Chargen, eine gesperrte Paprika-Charge `CH-2026-11-0233` mit
n. i. O.-Wareneingangsprüfung und der automatisch angelegten Abweichung, zwei Prüfpläne
(Wareneingang Paprika, Inprozesskontrolle der Baugruppe alle 50 Stk), eine offene Abweichung vom
Terminal der Montagelinie und eine abgeschlossene aus der Mischlinie, ERP-Rückmeldungen in der
Outbox (je Linie eine aufgegebene Endrückmeldung), fünf Wartungspläne (fällig, bald fällig, nach
Betriebsstunden, nach Stückzahl, heute erledigt) und zwei Störmeldungen (offen zum Stillstand der
Mischlinie 2, behoben an der Montagelinie A).

## Ablauf (ca. 15 Minuten)

1. **Dashboard** (`demo-werker`): „Letzte 7 Tage“ – OEE je Linie, Verlauf, Stillstands-Pareto.
2. **Terminal, Mischlinie 1** (`demo-werker`): Auftrag 4500123987 starten, Rohstoff-Charge
   `CH-2026-10-0417` scannen, beim Schritt „Paprika einwiegen“ den Waagenwert übernehmen
   (die Simulator-Waage steht je Zyklus 15 s auf 50 kg), Schritte quittieren, Menge buchen.
   Ausschuss ohne Kommentar lehnt das Beispiel-Plugin `pflichtkommentar` ab.
3. **Chargen** (`demo-qualitaet`): Rückverfolgung der Charge der Mischung aus Auftrag 4500123986 –
   rückwärts zu den Rohstoff-Chargen, vorwärts von `CH-2026-10-0417`.
4. **Prüfungen** (`demo-werker`, Terminal Montagelinie A): die fällige Inprozesskontrolle
   erfassen; ein Drehmoment über 2,7 Nm ist n. i. O. und braucht einen Kommentar.
5. **Qualität** (`demo-qualitaet`): Reiter „Regelkarte“ – Inprozesskontrolle Schaltkasten,
   Drehmoment: die letzte Schicht driftet, die Regeln nach Western Electric schlagen an.
   Reiter „Abweichungen“: die Abweichung zur Paprika-Lieferung `CH-2026-11-0233` bewerten und
   mit Ursache und Maßnahme abschließen – vorher sperrt sie die Freigabe, danach geht sie nur als
   Sonderfreigabe. Am Terminal meldet „Abweichung melden“ eine neue zum laufenden Auftrag; eine
   Quittung außerhalb der Toleranz legt automatisch eine an.
6. **Rezepturen** (`demo-qualitaet`): Version 2 als Entwurf ansehen und freigeben.
7. **Aufträge** (`demo-planer`): CSV importieren, 4500124002 freigeben.
   **Leitstand** (`demo-planer`): 4500123990 aus „Nicht eingeplant“ auf eine Linie ziehen,
   Warteschlangen umsortieren; Plan-Zeiten und Ampel rechnen sofort neu.
8. **ERP-Rückmeldungen** (`demo-planer`): Filter „Aufgegeben“, Endrückmeldung erneut senden
   (zugestellt wird sie mit `MES_ERP_ADAPTER=mock`).
9. **Instandhaltung** (`demo-instandhaltung`): „Mischwerkzeug prüfen und reinigen“ ist fällig –
   durchführen und quittieren, das Intervall beginnt neu. Reiter „Störmeldungen“: „Öldosierung
   undicht“ annehmen und mit Maßnahme als behoben melden. Am Terminal (`demo-werker`) zeigt die
   Leiste fällige Wartungen der Linie, „Störung melden“ meldet eine neue.
10. **Plugins** (`demo-admin`): das aktive Beispiel-Plugin und seine Hooks.

## Nicht Teil der Demodaten

Echte Maschinenanbindung (OPC UA, Modbus, RS-232), produktive Keycloak-Benutzer, mehrere Werke.
Nach einem Vorführdurchlauf ist Mischlinie 1 belegt: `sh demo.sh --neu` stellt den Ausgangsstand
wieder her.
