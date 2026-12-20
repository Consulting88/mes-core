<!--
SPDX-FileCopyrightText: 2026 Tedex
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# SAP S/4HANA anbinden

MES Core holt freigegebene Fertigungsaufträge aus SAP und meldet Mengen, Abschluss und
Chargenverbrauch zurück. Der Adapter `sap` spricht die Standard-OData-v2-APIs von S/4HANA
(Cloud und On-Premise); Code: `backend/app/integrations/sap_odata.py`.

| Richtung | API | Entität |
|---|---|---|
| Aufträge lesen | `API_PRODUCTION_ORDER_2_SRV` | `A_ProductionOrder_2` (+ `to_ProductionOrderOperation`) |
| Menge, Ausschuss, Abschluss | `API_PROD_ORDER_CONFIRMATION_2_SRV` | `ProdnOrdConf2` (Zeitrückmeldung) |
| Chargenverbrauch | `API_MATERIAL_DOCUMENT_SRV` | `A_MaterialDocumentHeader` (Bewegungsart 261/262) |

## Voraussetzungen in SAP

- Ein Kommunikationsbenutzer mit Basic Auth und eine Kommunikationsvereinbarung, die die drei
  APIs freigibt. Aufträge und Rückmeldungen gehören in S/4HANA Cloud zum Szenario
  *Production Planning Integration* (`SAP_COM_0104`); die Materialbeleg-API braucht ein
  Szenario für Bestandsbuchungen.
- Materialnummern in SAP und im MES-Materialstamm stimmen überein; Einheiten werden
  übersetzt (`KG` → `kg`, `ST`/`PC` → `Stk`, …).
- Rückgemeldet wird auf **einen** Vorgang je Auftrag (Standard `0010`, Folge `0`).
  Aufträge mit mehreren rückmeldepflichtigen Vorgängen brauchen eine eigene Abbildung.

## Einstellungen

In `deploy/.env` (oder als Umgebungsvariablen bzw. YAML über `MES_CONFIG_FILE`):

```
MES_ERP_ADAPTER=sap
MES_SAP_URL=https://my-s4.example.com
MES_SAP_MANDANT=100
MES_SAP_BENUTZER=MES_COMM
MES_SAP_PASSWORT=…
MES_SAP_WERK=1010
MES_SAP_VORGANG=0010
MES_ERP_ARBEITSPLATZ_LINIE={"MISCH01": "werk1/mischerei/linie1"}
MES_ERP_ABRUF_INTERVALL_S=300
```

| Einstellung | Bedeutung |
|---|---|
| `MES_SAP_URL` | Basis-URL des Systems (Pflicht) |
| `MES_SAP_MANDANT` | `sap-client`; leer = Standardmandant |
| `MES_SAP_BENUTZER`, `MES_SAP_PASSWORT` | Kommunikationsbenutzer (Basic Auth) |
| `MES_SAP_API_KEY` | nur für die Sandbox des SAP Business Accelerator Hub (Header `APIKey`) |
| `MES_SAP_WERK` | nur Aufträge dieses Werks (`ProductionPlant`) |
| `MES_SAP_VORGANG`, `MES_SAP_FOLGE` | Vorgang und Folge der Rückmeldung (`0010`, `0`) |
| `MES_SAP_TIMEOUT_S` | Zeitlimit je Anfrage (30 s) |
| `MES_ERP_UNKLAR_WARTEZEIT_S` | unklarer Ausgang: so lange nach Beginn der Buchung ist „nicht gebucht“ gesperrt (600 s) |
| `MES_SAP_CA_DATEI` | eigene CA für das TLS-Zertifikat |
| `MES_ERP_ARBEITSPLATZ_LINIE` | Arbeitsplatz des ersten Vorgangs → Linie (UNS-Pfad) |

## Verhalten

- **Abruf:** freigegeben (`OrderIsReleased eq 'X'`) und nicht technisch abgeschlossen, optional
  je Werk; SAP blättert serverseitig (`__next`), MES Core folgt. Der Import selbst ist derselbe
  wie bei CSV und REST (Vorschau, Importlog, keine Änderung laufender Aufträge).
- **Rückmeldung:** über die Outbox mit Wiederholung, Backoff und Reihenfolge je Auftrag.
  Schreibzugriffe holen ein CSRF-Token; läuft es ab, wird es einmal erneuert.
- **Schlüssel im Belegtext:** Der Schlüssel der Rückmeldung steht im Rückmeldetext
  (`ConfirmationText`) bzw., auf 25 Zeichen gekürzt, im Kopftext des Materialbelegs. Vor jeder
  Buchung sucht MES Core einen Beleg mit diesem Text; Stornobelege und stornierte Belege zählen
  nicht. Liefert SAP Belege mit anderem Text, wirkt der Filter nicht, und es wird nichts gebucht.
- **Sicher nicht gebucht, wird wiederholt:** Die Verbindung kam nicht zustande, die Suche oder das
  Holen des CSRF-Tokens ist gescheitert, oder SAP hat die Buchung mit 4xx abgelehnt (außer 408).
  Fachliche Ablehnungen zeigen die SAP-Meldung in der Oberfläche „ERP-Rückmeldungen“.
- **Ausgang unklar, wird nie blind wiederholt:** siehe nächster Abschnitt.

## Ausgang unklar

Geht eine Buchung an SAP und kommt keine verwertbare Antwort zurück, weiß MES Core nicht, ob
gebucht wurde: Zeitüberschreitung, abgebrochene Verbindung, 5xx (auch von einem Proxy davor), 408,
unlesbare Antwort oder Absturz bzw. Neustart von MES Core während der Buchung. SAP könnte die
Anfrage auch später noch ausführen. Eine erneute Buchung würde die Menge dann verdoppeln.

Deshalb wird der Beginn jeder Buchung dauerhaft gespeichert, **bevor** sie losgeht. Steht ihr
Ausgang nicht fest, gilt:

1. Die Rückmeldung wird „Unklar“ (Ereignis `erp_rueckmeldung.unklar`); spätere Rückmeldungen
   desselben Auftrags warten.
2. MES Core sucht den Beleg weiter, erst nach 10 Sekunden, dann seltener, höchstens stündlich.
   Findet es ihn, gilt die Rückmeldung als gesendet.
3. Bleibt die Suche erfolglos, entscheidet ein Mensch mit dem Recht `erp_rueckmeldung.senden`
   (Planer) unter „ERP-Rückmeldungen“, nachdem er in SAP nachgesehen hat. Den Suchtext zeigt die
   Oberfläche:
   - **Ist in SAP gebucht** mit der Belegnummer (Ereignis `erp_rueckmeldung.als_gebucht_gemeldet`)
   - **Nicht gebucht, erneut senden** (Ereignis `erp_rueckmeldung.als_nicht_gebucht_gemeldet`);
     erst nach der Wartezeit `MES_ERP_UNKLAR_WARTEZEIT_S`. Vor dem erneuten Buchen sucht MES Core
     noch einmal.

Automatisch nachgebucht wird auch nach langer Zeit nicht: Wie lange SAP eine Anfrage noch ausführen
kann, hängt von der Anlage ab, und eine falsche Menge ist schlimmer als eine wartende Rückmeldung.
Die Wartezeit sollte länger sein als die längste Laufzeit, die SAP und die Proxys davor einer Anfrage
erlauben; bitte mit der SAP-Basis abstimmen. Die 600 Sekunden sind eine Annahme, kein Wert aus SAP.

Die ersten 25 Zeichen des Schlüssels sind bei zufälligen IDs (wie vom Terminal) praktisch eindeutig.
Vergibt ein anderes System über die REST-API fortlaufende IDs, können sich zwei Verbrauchsbuchungen
darin gleichen. Findet die Suche dann einen Beleg, ist nicht sicher, zu welcher er gehört: Die
Rückmeldung wird „Unklar“, und ein Mensch vergleicht Auftrag, Material und Menge in SAP.

**Update von 0.3.0:** vor der Migration das Backend anhalten (`docker compose stop backend`), damit
kein alter Worker währenddessen bucht. Danach die Rückmeldungen mit Status „Unklar“ prüfen.

Ausprobieren ohne SAP: `MES_ERP_ADAPTER=mock` mit `MES_ERP_MOCK_UNKLARQUOTE=0.5`.

## Stand

Gebaut nach der Dokumentation der SAP-APIs und getestet gegen ein simuliertes SAP
(`backend/tests/test_erp_sap.py`, unklarer Ausgang und Absturz:
`backend/tests/integration/test_erp_doppelbuchung.py`). Gegen ein echtes S/4HANA noch nicht
erprobt – vor dem Produktivbetrieb mit einem Testmandanten prüfen, vor allem die Pflichtfelder der
Zeitrückmeldung, die Filterbarkeit von `ConfirmationText` und `MaterialDocumentHeaderText` und die
Kennzeichen für stornierte Belege (`IsReversed`, `IsReversal`, `GoodsMovementIsCancelled`,
`ReversedMaterialDocument`).
