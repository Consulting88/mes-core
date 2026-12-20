// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Kurze Namen für die aus der OpenAPI generierten Typen (src/api/schema.ts, `pnpm gen:api`).

import type { components } from "./schema";

type Schemas = components["schemas"];

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export type Material = Schemas["MaterialOut"];
export type MaterialCreate = Schemas["MaterialCreate"];
export type MaterialUpdate = Schemas["MaterialUpdate"];

export type Equipment = Schemas["EquipmentOut"];
export type EquipmentCreate = Schemas["EquipmentCreate"];
export type EquipmentUpdate = Schemas["EquipmentUpdate"];
export type EquipmentType = Equipment["typ"];
export type AnlagenImportBericht = Schemas["AnlagenImportBericht"];

export type RezepturSummary = Schemas["RezepturSummary"];
export type Rezeptur = Schemas["RezepturOut"];
export type RezepturUpdate = Schemas["RezepturUpdate"];
export type RezepturInhalt = Rezeptur["inhalt"];
export type RezepturStatus = Rezeptur["status"];

export type Person = Schemas["PersonalOut"];

export type Auftrag = Schemas["AuftragOut"];
export type AuftragStatus = Schemas["JobOrderStatus"];
export type ImportBericht = Schemas["ImportBerichtOut"];
export type ImportErgebnis = Schemas["ImportErgebnis"];
export type ImportLauf = Schemas["ImportLaufOut"];
export type ErpInfo = Schemas["ErpInfo"];

export type ErpRueckmeldung = Schemas["RueckmeldungOut"];
export type ErpRueckmeldungStatus = Schemas["RueckmeldeStatus"];
export type ErpRueckmeldungZusammenfassung = Schemas["Zusammenfassung"];
export type PluginInfo = Schemas["PluginOut"];

export type Ausfuehrung = Schemas["AusfuehrungOut"];
export type Schritt = Schemas["SchrittOut"];
export type Sollparameter = Schemas["SollparameterSchema-Output"];
export type Buchung = Schemas["BuchungOut"];
export type Stillstand = Schemas["StillstandOut"];
export type Stillstandsgrund = Schemas["GrundOut"];
export type TagWert = Schemas["TagWertOut"];
export type Verlaufspunkt = Schemas["VerlaufspunktOut"];
export type EdgeStatus = Schemas["EdgeOut"];
export type Charge = Schemas["ChargeOut"];
export type ChargenKnoten = Schemas["KnotenOut"];
export type ChargenPosition = Schemas["PositionOut"];

export type OeeAuswertung = Schemas["AuswertungOut"];
export type OeeLinie = Schemas["LinieOut"];
export type OeeKennzahlen = Schemas["KennzahlenOut"];
export type OeeFenster = Schemas["FensterOut"];
export type OeePareto = Schemas["ParetoOut"];
export type OeeParetoEintrag = Schemas["ParetoEintragOut"];
export type Schichtmodell = Schemas["SchichtmodellOut"];

export type Pruefplan = Schemas["PruefplanOut"];
export type Pruefmerkmal = Schemas["MerkmalOut"];
export type MerkmalEingabe = Schemas["MerkmalSchema"];
export type PruefAnlass = Schemas["PruefAnlass"];
export type MerkmalArt = Schemas["MerkmalArt"];
export type Pruefstand = Schemas["PruefstandOut"];
export type Pruefung = Schemas["PruefungOut"];
export type PruefErgebnis = Schemas["MerkmalErgebnisOut"];
export type Regelkarte = Schemas["RegelkarteOut"];
export type Regelpunkt = Schemas["RegelpunktOut"];

export type Abweichung = Schemas["AbweichungOut"];
export type AbweichungsStatus = Schemas["AbweichungsStatus"];
export type AbweichungsKlasse = Schemas["AbweichungsKlasse"];
export type AbweichungsQuelle = Schemas["AbweichungsQuelle"];

export type Leitstand = Schemas["LeitstandOut"];
export type LeitstandLinie = Schemas["LeitstandLinieOut"];
export type LeitstandKarte = Schemas["LeitstandKarteOut"];

export type Wartungsplan = Schemas["WartungsplanOut"];
export type Wartung = Schemas["WartungOut"];
export type Durchfuehrung = Schemas["DurchfuehrungOut"];
export type Faelligkeit = Schemas["Faelligkeit"];
export type IntervallArt = Schemas["IntervallArt"];
export type Stoermeldung = Schemas["StoermeldungOut"];
export type StoerungStatus = Schemas["StoerungStatus"];
