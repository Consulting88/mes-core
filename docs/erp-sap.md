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
| `MES_SAP_CA_DATEI` | eigene CA für das TLS-Zertifikat |
| `MES_ERP_ARBEITSPLATZ_LINIE` | Arbeitsplatz des ersten Vorgangs → Linie (UNS-Pfad) |

## Verhalten

- **Abruf:** freigegeben (`OrderIsReleased eq 'X'`) und nicht technisch abgeschlossen, optional
  je Werk; SAP blättert serverseitig (`__next`), MES Core folgt. Der Import selbst ist derselbe
  wie bei CSV und REST (Vorschau, Importlog, keine Änderung laufender Aufträge).
- **Rückmeldung:** über die Outbox mit Wiederholung, Backoff und Reihenfolge je Auftrag.
  Schreibzugriffe holen ein CSRF-Token; läuft es ab, wird es einmal erneuert.
- **Idempotenz:** SAP kennt keine Idempotenzschlüssel. Der Schlüssel der Rückmeldung steht
  deshalb im Rückmeldetext (`ConfirmationText`) bzw. im Kopftext des Materialbelegs, und vor
  dem Buchen sucht MES Core nach einem Beleg mit diesem Text. Wiederholungen nach einem
  Zeitüberschreitungsfehler buchen so nicht doppelt.
- **Fehler:** Netz, Anmeldung, Last und Wartung (5xx, 401, 403, 429) gelten als vorübergehend,
  fachliche Ablehnungen (4xx) zeigen die SAP-Meldung in der Oberfläche „ERP-Rückmeldungen“.

## Stand

Gebaut nach der Dokumentation der SAP-APIs und getestet gegen ein simuliertes SAP
(`backend/tests/test_erp_sap.py`). Gegen ein echtes S/4HANA noch nicht erprobt – vor dem
Produktivbetrieb mit einem Testmandanten prüfen, vor allem die Pflichtfelder der Zeitrückmeldung
und die Filterbarkeit von `ConfirmationText` und `MaterialDocumentHeaderText`.
