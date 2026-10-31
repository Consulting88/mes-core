// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Seite „Ausschussbegründungen“ des Beispiel-Plugins Pflichtkommentar.
// ES-Modul ohne Build-Schritt: mount(element, kontext) rendert, die Rückgabe räumt auf.
// kontext: { seite, sprache, benutzer, basis, api: { get, post, patch, put } }

const TEXTE = {
  de: {
    titel: "Ausschussbegründungen",
    info: (n, schwelle) =>
      `${n} Mengenbuchungen geprüft; Ausschuss über ${schwelle} braucht einen Kommentar.`,
    leer: "Noch keine Ausschussmeldungen seit dem Start.",
    spalten: ["Zeit", "Auftrag", "Ausschuss", "Begründung"],
    fehler: "Daten konnten nicht geladen werden",
  },
  en: {
    titel: "Scrap reasons",
    info: (n, schwelle) => `${n} bookings checked; scrap above ${schwelle} needs a comment.`,
    leer: "No scrap reported since start.",
    spalten: ["Time", "Order", "Scrap", "Reason"],
    fehler: "Could not load data",
  },
};

function el(tag, text, style) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = String(text);
  if (style) node.style.cssText = style;
  return node;
}

export function mount(element, kontext) {
  const t = TEXTE[kontext.sprache] ?? TEXTE.de;
  let aktiv = true;
  element.replaceChildren(
    el("h1", t.titel, "font-size:1.5rem;font-weight:700;margin-bottom:0.5rem"),
    el("p", "…"),
  );

  kontext.api
    .get(`${kontext.basis}/ausschuss`)
    .then((bericht) => {
      if (!aktiv) return;
      const info = el("p", t.info(bericht.geprueft, bericht.schwelle), "margin-bottom:1rem");
      if (bericht.meldungen.length === 0) {
        element.replaceChildren(element.firstChild, info, el("p", t.leer));
        return;
      }
      const tabelle = el("table", undefined, "width:100%;border-collapse:collapse");
      const kopf = el("tr");
      for (const spalte of t.spalten) {
        kopf.append(el("th", spalte, "text-align:left;padding:0.25rem 0.5rem"));
      }
      tabelle.append(kopf);
      for (const m of bericht.meldungen) {
        const zeile = el("tr", undefined, "border-top:1px solid #e2e8f0");
        const zeit = m.zeitpunkt ? new Date(m.zeitpunkt).toLocaleString(kontext.sprache) : "";
        for (const wert of [zeit, m.erp_nr, m.ausschuss, m.kommentar]) {
          zeile.append(el("td", wert, "padding:0.25rem 0.5rem"));
        }
        tabelle.append(zeile);
      }
      element.replaceChildren(element.firstChild, info, tabelle);
    })
    .catch((fehler) => {
      if (aktiv) element.append(el("p", `${t.fehler}: ${fehler.message}`, "color:#b91c1c"));
    });

  return () => {
    aktiv = false;
    element.replaceChildren();
  };
}
