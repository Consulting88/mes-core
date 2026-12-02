// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import { normalizeDecimal } from "../api/forms";
import type { Pruefmerkmal, Pruefplan, Pruefstand } from "../api/types";
import { Badge, Button, ErrorBanner, inputClass } from "../components/ui";
import { istZahl } from "../terminal/toleranz";
import { ausserhalb, grenzenText } from "./qm";

type Bewertung = "offen" | "io" | "nio";

function bewerte(m: Pruefmerkmal, werte: string[], fehlerhaft: string): Bewertung {
  if (m.art === "attributiv") {
    if (!/^\d+$/.test(fehlerhaft.trim()) || Number(fehlerhaft) > m.stichprobe) return "offen";
    return Number(fehlerhaft) === 0 ? "io" : "nio";
  }
  if (!werte.every(istZahl)) return "offen";
  return werte.some((w) => ausserhalb(m, w)) ? "nio" : "io";
}

/**
 * Erfasst eine Prüfung nach dem Prüfplan: Einzelwerte je quantitativem Merkmal, fehlerhafte
 * Teile je attributivem. Zeigt i. O./n. i. O. schon beim Tippen; n. i. O. braucht einen
 * Kommentar. ``gross`` für das Werkerterminal (Touch, Handschuhe).
 */
export function PruefungFormular({
  plan,
  url,
  gross = false,
  onErfasst,
  onAbbrechen,
}: {
  plan: Pruefplan;
  url: string;
  gross?: boolean;
  onErfasst: (stand: Pruefstand) => void;
  onAbbrechen: () => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  // Eine ID je Formular: ein zweites Tippen oder eine Wiederholung erfasst nicht doppelt.
  const pruefungId = useRef(crypto.randomUUID());
  const [werte, setWerte] = useState<Record<string, string[]>>(() =>
    Object.fromEntries(
      plan.merkmale
        .filter((m) => m.art === "quantitativ")
        .map((m) => [m.name, Array.from({ length: m.stichprobe }, () => "")]),
    ),
  );
  const [fehlerhaft, setFehlerhaft] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      plan.merkmale.filter((m) => m.art === "attributiv").map((m) => [m.name, "0"]),
    ),
  );
  const [kommentar, setKommentar] = useState("");
  const bewertungen = plan.merkmale.map((m) =>
    bewerte(m, werte[m.name] ?? [], fehlerhaft[m.name] ?? ""),
  );
  const vollstaendig = bewertungen.every((b) => b !== "offen");
  const nio = bewertungen.includes("nio");
  const kommentarFehlt = nio && !kommentar.trim();

  const erfassen = useMutation({
    mutationFn: () =>
      api.post<Pruefstand>(url, {
        id: pruefungId.current,
        merkmale: plan.merkmale.map((m) =>
          m.art === "quantitativ"
            ? { name: m.name, werte: (werte[m.name] ?? []).map(normalizeDecimal) }
            : { name: m.name, fehlerhaft: Number(fehlerhaft[m.name] ?? "0") },
        ),
        kommentar,
      }),
    onSuccess: onErfasst,
  });

  const feld = `${inputClass} text-right ${gross ? "w-28 py-3 text-xl font-bold" : "w-20"}`;

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        erfassen.mutate();
      }}
    >
      <p className={gross ? "text-lg text-slate-600" : "text-sm text-slate-600"}>
        {plan.bezeichnung}
      </p>
      {plan.merkmale.map((m, i) => {
        const bewertung = bewertungen[i] ?? "offen";
        return (
          <fieldset
            key={m.name}
            className={`flex flex-col gap-2 rounded-lg border-2 p-3 ${
              bewertung === "nio"
                ? "border-red-300 bg-red-50"
                : bewertung === "io"
                  ? "border-emerald-200"
                  : "border-slate-200"
            }`}
          >
            <legend className="px-1">
              <span className={`font-semibold ${gross ? "text-lg" : ""}`}>{m.name}</span>{" "}
              <span className="text-sm text-slate-500">
                {grenzenText(m)} · n = {m.stichprobe}
              </span>
            </legend>
            <div className="flex flex-wrap items-center gap-2">
              {m.art === "quantitativ" ? (
                (werte[m.name] ?? []).map((w, nr) => (
                  <input
                    // Die Stichprobe hat eine feste Länge; die Position ist der Schlüssel.
                    key={nr}
                    inputMode="decimal"
                    aria-label={t("qm.einzelwert", { merkmal: m.name, nr: nr + 1 })}
                    aria-invalid={ausserhalb(m, w)}
                    className={`${feld} ${ausserhalb(m, w) ? "border-red-500 text-red-800" : ""}`}
                    value={w}
                    onChange={(e) => {
                      const neu = [...(werte[m.name] ?? [])];
                      neu[nr] = e.target.value;
                      setWerte({ ...werte, [m.name]: neu });
                    }}
                  />
                ))
              ) : (
                <label className="flex items-center gap-2">
                  <input
                    inputMode="numeric"
                    aria-label={t("qm.fehlerhafteTeile", { merkmal: m.name })}
                    className={feld}
                    value={fehlerhaft[m.name] ?? ""}
                    onChange={(e) => setFehlerhaft({ ...fehlerhaft, [m.name]: e.target.value })}
                  />
                  <span className="text-sm text-slate-600">
                    {t("qm.vonFehlerhaft", { n: m.stichprobe })}
                  </span>
                </label>
              )}
              <span className="ml-auto">
                {bewertung === "offen" ? (
                  <Badge>{t("qm.offen")}</Badge>
                ) : (
                  <Badge tone={bewertung === "io" ? "ok" : "bad"}>{t(`qm.${bewertung}`)}</Badge>
                )}
              </span>
            </div>
          </fieldset>
        );
      })}
      {nio && (
        <label className="flex flex-col gap-1">
          <span className={`font-semibold ${kommentarFehlt ? "text-red-700" : ""}`}>
            {t("qm.nioBegruenden")}
          </span>
          <textarea
            rows={2}
            className={`${inputClass} ${gross ? "text-lg" : ""}`}
            value={kommentar}
            onChange={(e) => setKommentar(e.target.value)}
          />
        </label>
      )}
      <ErrorBanner error={erfassen.error} />
      <div className="flex justify-end gap-2">
        <Button className={gross ? "px-6 py-4 text-lg" : ""} onClick={onAbbrechen}>
          {t("common.abbrechen")}
        </Button>
        <Button
          type="submit"
          variant={nio ? "danger" : "ok"}
          className={gross ? "px-6 py-4 text-lg" : ""}
          disabled={!vollstaendig || kommentarFehlt || erfassen.isPending}
        >
          {nio ? t("qm.nioErfassen") : t("qm.ioErfassen")}
        </Button>
      </div>
    </form>
  );
}
