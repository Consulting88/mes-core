// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import { normalizeDecimal } from "../api/forms";
import type { Ausfuehrung, Stillstandsgrund } from "../api/types";
import { Button, ErrorBanner, inputClass } from "../components/ui";
import { formatZahl, istZahl } from "./toleranz";

function TerminalDialog({
  titel,
  onClose,
  children,
}: {
  titel: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div className="fixed inset-0 z-20 flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4">
      <div
        role="dialog"
        aria-label={titel}
        className="flex w-full max-w-2xl flex-col gap-4 rounded-2xl bg-white p-6 shadow-2xl"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-2xl font-bold">{titel}</h2>
          <Button className="px-5 py-3 text-lg" onClick={onClose} aria-label={t("common.close")}>
            ✕
          </Button>
        </div>
        {children}
      </div>
    </div>
  );
}

const TASTEN = ["7", "8", "9", "4", "5", "6", "1", "2", "3", ",", "0", "⌫"] as const;

/** Ziffernblock für Handschuhe und Touch: große Tasten, Dezimalkomma. */
function Ziffernblock({ onTaste }: { onTaste: (taste: (typeof TASTEN)[number]) => void }) {
  return (
    <div className="grid grid-cols-3 gap-2">
      {TASTEN.map((taste) => (
        <button
          key={taste}
          type="button"
          aria-label={taste === "⌫" ? "Löschen" : taste}
          onClick={() => onTaste(taste)}
          className="rounded-xl border border-slate-300 bg-slate-50 py-4 text-2xl font-semibold active:bg-slate-200"
        >
          {taste}
        </button>
      ))}
    </div>
  );
}

function tippe(wert: string, taste: (typeof TASTEN)[number]): string {
  if (taste === "⌫") return wert.slice(0, -1);
  if (taste === "," && wert.includes(",")) return wert;
  if (wert === "0" && taste !== ",") return taste;
  return (wert + taste).slice(0, 12);
}

export function MengeDialog({
  ausfuehrung,
  onClose,
  onGebucht,
}: {
  ausfuehrung: Ausfuehrung;
  onClose: () => void;
  onGebucht: (neu: Ausfuehrung) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [feld, setFeld] = useState<"menge" | "ausschuss">("menge");
  const [werte, setWerte] = useState({ menge: "", ausschuss: "" });
  const [korrektur, setKorrektur] = useState(false);
  const [kommentar, setKommentar] = useState("");
  // Eine ID je Dialog: ein zweites Tippen oder ein Wiederholungsversuch bucht nicht doppelt.
  const buchungId = useRef(crypto.randomUUID());
  const { auftrag } = ausfuehrung;

  const zahl = (w: string) => (w === "" ? "0" : normalizeDecimal(w));
  const vorzeichen = korrektur ? "-" : "";
  const leer = zahl(werte.menge) === "0" && zahl(werte.ausschuss) === "0";
  const gueltig = [werte.menge, werte.ausschuss].every((w) => w === "" || istZahl(w));

  const buchen = useMutation({
    mutationFn: () =>
      api.post<Ausfuehrung>(`/api/v1/auftraege/${auftrag.id}/buchungen`, {
        id: buchungId.current,
        menge: zahl(werte.menge) === "0" ? "0" : vorzeichen + zahl(werte.menge),
        ausschuss: zahl(werte.ausschuss) === "0" ? "0" : vorzeichen + zahl(werte.ausschuss),
        kommentar,
      }),
    onSuccess: onGebucht,
  });

  const anzeigen = (art: "menge" | "ausschuss", label: string) => (
    <button
      type="button"
      onClick={() => setFeld(art)}
      className={`flex flex-col items-start rounded-xl border-2 p-4 text-left ${
        feld === art ? "border-blue-600 bg-blue-50" : "border-slate-200"
      }`}
    >
      <span className="text-sm text-slate-600">{label}</span>
      <span className="text-3xl font-bold tabular-nums">
        {vorzeichen}
        {werte[art] || "0"} <span className="text-lg text-slate-500">{auftrag.einheit}</span>
      </span>
    </button>
  );

  return (
    <TerminalDialog titel={t("terminal.mengeBuchen")} onClose={onClose}>
      <p className="text-slate-600">
        {t("terminal.bisher", {
          menge: formatZahl(ausfuehrung.istmenge, i18n.language),
          ausschuss: formatZahl(ausfuehrung.ausschuss, i18n.language),
          einheit: auftrag.einheit,
        })}
      </p>
      <div className="grid grid-cols-2 gap-3">
        {anzeigen("menge", t("terminal.gutmenge"))}
        {anzeigen("ausschuss", t("terminal.ausschuss"))}
      </div>
      <Ziffernblock
        onTaste={(taste) => setWerte({ ...werte, [feld]: tippe(werte[feld], taste) })}
      />
      <label className="flex items-center gap-3 text-lg">
        <input
          type="checkbox"
          className="h-6 w-6"
          checked={korrektur}
          onChange={(e) => setKorrektur(e.target.checked)}
        />
        {t("terminal.korrektur")}
      </label>
      {korrektur && (
        <label className="flex flex-col gap-1">
          <span className="font-semibold">{t("terminal.korrekturGrund")}</span>
          <input
            className={`${inputClass} py-3 text-lg`}
            value={kommentar}
            onChange={(e) => setKommentar(e.target.value)}
          />
        </label>
      )}
      <ErrorBanner error={buchen.error} />
      <Button
        variant="primary"
        className="py-4 text-xl"
        disabled={leer || !gueltig || (korrektur && !kommentar.trim()) || buchen.isPending}
        onClick={() => buchen.mutate()}
      >
        {t("terminal.buchen")}
      </Button>
    </TerminalDialog>
  );
}

export function UnterbrechenDialog({
  ausfuehrung,
  onClose,
  onFertig,
}: {
  ausfuehrung: Ausfuehrung;
  onClose: () => void;
  onFertig: (neu: Ausfuehrung) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const [grund, setGrund] = useState<string | null>(null);
  const [kommentar, setKommentar] = useState("");
  const gruende = useQuery({
    queryKey: ["stillstandsgruende", "aktiv"],
    queryFn: () => api.get<Stillstandsgrund[]>("/api/v1/stillstandsgruende", { aktiv: true }),
  });
  const { auftrag } = ausfuehrung;

  const unterbrechen = useMutation({
    mutationFn: () =>
      api.post<Ausfuehrung>(
        `/api/v1/auftraege/${auftrag.id}/unterbrechen`,
        { grund_id: grund, kommentar },
        auftrag.version,
      ),
    onSuccess: onFertig,
  });

  return (
    <TerminalDialog titel={t("terminal.warumStillstand")} onClose={onClose}>
      <ErrorBanner error={gruende.error} />
      <div className="grid grid-cols-2 gap-3">
        {gruende.data?.map((g) => (
          <button
            key={g.id}
            type="button"
            aria-pressed={grund === g.id}
            onClick={() => setGrund(g.id)}
            className={`rounded-xl border-2 p-4 text-left text-lg font-semibold ${
              grund === g.id ? "border-amber-500 bg-amber-50" : "border-slate-200"
            }`}
          >
            {g.bezeichnung}
            {g.geplant && (
              <span className="block text-sm font-normal text-slate-500">
                {t("terminal.geplant")}
              </span>
            )}
          </button>
        ))}
      </div>
      <label className="flex flex-col gap-1">
        <span className="font-semibold">{t("terminal.kommentarOptional")}</span>
        <input
          className={`${inputClass} py-3 text-lg`}
          value={kommentar}
          onChange={(e) => setKommentar(e.target.value)}
        />
      </label>
      <ErrorBanner error={unterbrechen.error} />
      <Button
        variant="warn"
        className="py-4 text-xl"
        disabled={!grund || unterbrechen.isPending}
        onClick={() => unterbrechen.mutate()}
      >
        ⏸ {t("terminal.unterbrechen")}
      </Button>
    </TerminalDialog>
  );
}

export function BeendenDialog({
  ausfuehrung,
  onClose,
  onFertig,
}: {
  ausfuehrung: Ausfuehrung;
  onClose: () => void;
  onFertig: (neu: Ausfuehrung) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { auftrag } = ausfuehrung;
  const offen = ausfuehrung.offene_pflichtschritte;
  const beenden = useMutation({
    mutationFn: () =>
      api.post<Ausfuehrung>(`/api/v1/auftraege/${auftrag.id}/beenden`, undefined, auftrag.version),
    onSuccess: onFertig,
  });
  const zahl = (w: string) => formatZahl(w, i18n.language);

  return (
    <TerminalDialog titel={t("terminal.beendenFrage", { nr: auftrag.erp_nr })} onClose={onClose}>
      <dl className="grid grid-cols-2 gap-3 text-lg">
        <dt className="text-slate-600">{t("terminal.gutmenge")}</dt>
        <dd className="font-bold">
          {zahl(ausfuehrung.istmenge)} / {zahl(auftrag.sollmenge)} {auftrag.einheit}
        </dd>
        <dt className="text-slate-600">{t("terminal.ausschuss")}</dt>
        <dd className="font-bold">
          {zahl(ausfuehrung.ausschuss)} {auftrag.einheit}
        </dd>
      </dl>
      {offen.length > 0 && (
        <p
          role="alert"
          className="rounded-xl border-2 border-red-300 bg-red-50 p-4 text-lg text-red-800"
        >
          {t("terminal.pflichtOffen", { schritte: offen.join(", ") })}
        </p>
      )}
      <ErrorBanner error={beenden.error} />
      <Button
        variant="primary"
        className="py-4 text-xl"
        disabled={offen.length > 0 || beenden.isPending}
        onClick={() => beenden.mutate()}
      >
        {t("terminal.beenden")}
      </Button>
    </TerminalDialog>
  );
}
