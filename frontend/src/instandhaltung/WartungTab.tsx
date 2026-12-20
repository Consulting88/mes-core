// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import { eingabeZahl, normalizeDecimal } from "../api/forms";
import type { Durchfuehrung, IntervallArt, Page, Wartung, Wartungsplan } from "../api/types";
import { useCan } from "../auth/me";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorBanner,
  Field,
  SidePanel,
  inputClass,
} from "../components/ui";
import { FAELLIGKEIT_TONE, WARTUNGSPLAENE_URL, zahl, zeitpunkt } from "./format";
import { useOrte } from "./useOrte";

const ARTEN: IntervallArt[] = ["tage", "betriebsstunden", "stueckzahl"];

export function FaelligkeitBadge({ plan }: { plan: Wartungsplan }) {
  const { t } = useTranslation();
  return plan.faelligkeit ? (
    <Badge tone={FAELLIGKEIT_TONE[plan.faelligkeit]}>
      {t(`ih.faelligkeit.${plan.faelligkeit}`)}
    </Badge>
  ) : (
    <Badge>{t("ih.faelligkeit.unbestimmt")}</Badge>
  );
}

function wert(t: TFunction, art: IntervallArt, n: string, locale: string) {
  return t(`ih.wert.${art}`, { n: zahl(n, locale) });
}

/** Fälligkeitsliste mit Durchführen und Pflege der Wartungspläne. */
export function WartungTab() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const darfPlanen = useCan("wartung.planen");
  const darfDurchfuehren = useCan("wartung.durchfuehren");
  const [nurFaellige, setNurFaellige] = useState(false);
  const [inaktive, setInaktive] = useState(false);
  const [durchfuehren, setDurchfuehren] = useState<Wartungsplan | null>(null);
  const [bearbeiten, setBearbeiten] = useState<Wartungsplan | "neu" | null>(null);
  const [meldung, setMeldung] = useState<string | null>(null);
  const liste = useQuery({
    queryKey: ["wartungsplaene", { nurFaellige, inaktive }],
    queryFn: () =>
      api.get<Wartungsplan[]>(WARTUNGSPLAENE_URL, {
        faellig: nurFaellige || undefined,
        inaktive: inaktive || undefined,
      }),
  });

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-slate-600">{t("ih.wartung.hinweis")}</p>
      <div className="flex flex-wrap items-center gap-4 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={nurFaellige}
            onChange={(e) => setNurFaellige(e.target.checked)}
          />
          {t("ih.wartung.nurFaellige")}
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={inaktive}
            onChange={(e) => setInaktive(e.target.checked)}
          />
          {t("ih.wartung.inaktive")}
        </label>
        {darfPlanen && (
          <Button variant="primary" className="ml-auto" onClick={() => setBearbeiten("neu")}>
            {t("ih.wartung.neu")}
          </Button>
        )}
      </div>
      {meldung && (
        <p role="status" className="text-sm font-medium text-emerald-800">
          {meldung}
        </p>
      )}
      <ErrorBanner error={liste.error} />
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("ih.wartung.status")}</th>
              <th className="px-4 py-3">{t("ih.wartung.wartung")}</th>
              <th className="px-4 py-3">{t("ih.wartung.equipment")}</th>
              <th className="px-4 py-3">{t("ih.wartung.standRest")}</th>
              <th className="px-4 py-3">{t("ih.wartung.letzteWartung")}</th>
              <th className="px-4 py-3" />
            </tr>
          </thead>
          <tbody>
            {liste.data?.map((p) => (
              <tr key={p.id} className="border-b border-slate-100 align-top last:border-0">
                <td className="px-4 py-3">
                  <FaelligkeitBadge plan={p} />
                  {!p.aktiv && (
                    <span className="ml-1 text-xs text-slate-500">{t("ih.wartung.inaktiv")}</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  <span className="font-semibold">{p.bezeichnung}</span>
                  {p.anweisung && (
                    <span className="block max-w-xs truncate text-xs text-slate-500">
                      {p.anweisung}
                    </span>
                  )}
                </td>
                <td className="px-4 py-3">
                  {p.equipment}
                  <span className="block font-mono text-xs text-slate-500">{p.uns_pfad}</span>
                </td>
                <td className="px-4 py-3 whitespace-nowrap tabular-nums">
                  {p.stand !== null ? wert(t, p.intervall_art, p.stand, i18n.language) : "–"}
                  {" / "}
                  {wert(t, p.intervall_art, p.intervall, i18n.language)}
                  <span className="block text-xs text-slate-500">
                    {p.faellig_am
                      ? t("ih.wartung.faelligAm", { datum: zeitpunkt(p.faellig_am, i18n.language) })
                      : p.rest !== null &&
                        (Number(p.rest) >= 0
                          ? t("ih.wartung.rest", {
                              wert: wert(t, p.intervall_art, p.rest, i18n.language),
                            })
                          : t("ih.wartung.drueber", {
                              wert: wert(
                                t,
                                p.intervall_art,
                                String(-Number(p.rest)),
                                i18n.language,
                              ),
                            }))}
                  </span>
                </td>
                <td className="px-4 py-3 whitespace-nowrap tabular-nums">
                  {zeitpunkt(p.letzte_wartung, i18n.language)}
                </td>
                <td className="px-4 py-3">
                  <div className="flex justify-end gap-2">
                    {darfDurchfuehren && (
                      <Button
                        aria-label={`${t("ih.wartung.durchfuehren")}: ${p.bezeichnung}`}
                        onClick={() => {
                          setMeldung(null);
                          setDurchfuehren(p);
                        }}
                      >
                        {t("ih.wartung.durchfuehren")}
                      </Button>
                    )}
                    {darfPlanen && (
                      <Button
                        aria-label={`${t("ih.wartung.bearbeiten")}: ${p.bezeichnung}`}
                        onClick={() => setBearbeiten(p)}
                      >
                        ✎
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {liste.data?.length === 0 && <Empty>{t("ih.wartung.keine")}</Empty>}
      </Card>
      {durchfuehren && (
        <DurchfuehrenPanel
          plan={durchfuehren}
          onClose={() => setDurchfuehren(null)}
          onQuittiert={() => {
            setDurchfuehren(null);
            setMeldung(t("ih.wartung.quittiert"));
          }}
        />
      )}
      {bearbeiten && (
        <PlanFormular
          plan={bearbeiten === "neu" ? null : bearbeiten}
          onClose={() => setBearbeiten(null)}
        />
      )}
    </div>
  );
}

function DurchfuehrenPanel({
  plan,
  onClose,
  onQuittiert,
}: {
  plan: Wartungsplan;
  onClose: () => void;
  onQuittiert: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const id = useRef(crypto.randomUUID());
  const [kommentar, setKommentar] = useState("");
  const historie = useQuery({
    queryKey: ["wartungsplan", plan.id, "durchfuehrungen"],
    queryFn: () =>
      api.get<Page<Wartung>>(`${WARTUNGSPLAENE_URL}/${plan.id}/durchfuehrungen`, { limit: 10 }),
  });
  const quittieren = useMutation({
    mutationFn: () =>
      api.post<Durchfuehrung>(`${WARTUNGSPLAENE_URL}/${plan.id}/durchfuehrungen`, {
        id: id.current,
        kommentar,
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["wartungsplaene"] });
      await queryClient.invalidateQueries({ queryKey: ["wartungsplan", plan.id] });
      onQuittiert();
    },
  });

  return (
    <SidePanel title={plan.bezeichnung} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <FaelligkeitBadge plan={plan} />
          <span>{plan.equipment}</span>
        </div>
        {plan.anweisung && (
          <div className="rounded-lg bg-slate-50 p-3 text-sm whitespace-pre-line">
            {plan.anweisung}
          </div>
        )}
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            quittieren.mutate();
          }}
        >
          <Field label={t("ih.wartung.kommentar")} hint={t("ih.wartung.kommentarHinweis")}>
            <textarea
              rows={3}
              className={inputClass}
              value={kommentar}
              onChange={(e) => setKommentar(e.target.value)}
            />
          </Field>
          <ErrorBanner error={quittieren.error} />
          <div className="flex justify-end">
            <Button type="submit" variant="ok" disabled={quittieren.isPending}>
              {t("ih.wartung.quittieren")}
            </Button>
          </div>
        </form>
        <div>
          <h3 className="mb-2 text-sm font-semibold">{t("ih.wartung.historie")}</h3>
          <ErrorBanner error={historie.error} />
          {historie.data?.items.length === 0 && (
            <p className="text-sm text-slate-500">{t("ih.wartung.keineHistorie")}</p>
          )}
          <ul className="flex flex-col gap-2 text-sm">
            {historie.data?.items.map((w) => (
              <li key={w.id} className="rounded-lg border border-slate-200 p-2">
                <span className="tabular-nums">{zeitpunkt(w.zeitpunkt, i18n.language)}</span> ·{" "}
                {w.benutzer}
                {w.faelligkeit && (
                  <span className="ml-2">
                    <Badge tone={FAELLIGKEIT_TONE[w.faelligkeit]}>
                      {t(`ih.faelligkeit.${w.faelligkeit}`)}
                    </Badge>
                  </span>
                )}
                {w.kommentar && <p className="mt-1 text-slate-600">{w.kommentar}</p>}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </SidePanel>
  );
}

function PlanFormular({ plan, onClose }: { plan: Wartungsplan | null; onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const orte = useOrte();
  const [equipmentId, setEquipmentId] = useState(plan?.equipment_id ?? "");
  const [bezeichnung, setBezeichnung] = useState(plan?.bezeichnung ?? "");
  const [anweisung, setAnweisung] = useState(plan?.anweisung ?? "");
  const [art, setArt] = useState<IntervallArt>(plan?.intervall_art ?? "tage");
  const [intervall, setIntervall] = useState(eingabeZahl(plan?.intervall ?? ""));
  const [vorwarnung, setVorwarnung] = useState(eingabeZahl(plan?.vorwarnung ?? "0"));
  const [letzte, setLetzte] = useState("");
  const [aktiv, setAktiv] = useState(plan?.aktiv ?? true);
  const speichern = useMutation({
    mutationFn: () => {
      const daten = {
        bezeichnung,
        anweisung,
        intervall_art: art,
        intervall: normalizeDecimal(intervall),
        vorwarnung: normalizeDecimal(vorwarnung || "0"),
      };
      if (plan) {
        return api.put<Wartungsplan>(
          `${WARTUNGSPLAENE_URL}/${plan.id}`,
          { ...daten, aktiv },
          plan.version,
        );
      }
      return api.post<Wartungsplan>(WARTUNGSPLAENE_URL, {
        ...daten,
        equipment_id: equipmentId,
        letzte_wartung: letzte ? new Date(letzte).toISOString() : null,
      });
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["wartungsplaene"] });
      onClose();
    },
  });

  return (
    <SidePanel
      title={plan ? t("ih.wartung.bearbeitenTitel") : t("ih.wartung.neu")}
      onClose={onClose}
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          speichern.mutate();
        }}
      >
        <Field label={t("ih.wartung.equipment")}>
          <select
            className={inputClass}
            value={equipmentId}
            disabled={plan !== null}
            onChange={(e) => setEquipmentId(e.target.value)}
          >
            <option value="">{t("common.bitteWaehlen")}</option>
            {orte.data?.map((o) => (
              <option key={o.id} value={o.id}>
                {o.bezeichnung} ({o.uns_pfad})
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("ih.wartung.bezeichnung")}>
          <input
            className={inputClass}
            maxLength={200}
            value={bezeichnung}
            onChange={(e) => setBezeichnung(e.target.value)}
          />
        </Field>
        <Field label={t("ih.wartung.anweisung")} hint={t("ih.wartung.anweisungHinweis")}>
          <textarea
            rows={3}
            className={inputClass}
            value={anweisung}
            onChange={(e) => setAnweisung(e.target.value)}
          />
        </Field>
        <div className="grid grid-cols-3 gap-3">
          <Field label={t("ih.wartung.art")}>
            <select
              className={inputClass}
              value={art}
              onChange={(e) => setArt(e.target.value as IntervallArt)}
            >
              {ARTEN.map((a) => (
                <option key={a} value={a}>
                  {t(`ih.art.${a}`)}
                </option>
              ))}
            </select>
          </Field>
          <Field label={t("ih.wartung.intervall")}>
            <input
              className={inputClass}
              inputMode="decimal"
              value={intervall}
              onChange={(e) => setIntervall(e.target.value)}
            />
          </Field>
          <Field label={t("ih.wartung.vorwarnung")}>
            <input
              className={inputClass}
              inputMode="decimal"
              value={vorwarnung}
              onChange={(e) => setVorwarnung(e.target.value)}
            />
          </Field>
        </div>
        <p className="text-xs text-slate-500">{t("ih.wartung.vorwarnungHinweis")}</p>
        {plan ? (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={aktiv} onChange={(e) => setAktiv(e.target.checked)} />
            {t("ih.wartung.aktiv")}
          </label>
        ) : (
          <Field label={t("ih.wartung.letzteWartung")} hint={t("ih.wartung.letzteWartungHinweis")}>
            <input
              type="datetime-local"
              className={inputClass}
              value={letzte}
              onChange={(e) => setLetzte(e.target.value)}
            />
          </Field>
        )}
        <ErrorBanner error={speichern.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t("common.abbrechen")}</Button>
          <Button
            type="submit"
            variant="primary"
            disabled={!equipmentId || !bezeichnung.trim() || !intervall || speichern.isPending}
          >
            {plan ? t("ih.wartung.speichern") : t("ih.wartung.anlegen")}
          </Button>
        </div>
      </form>
    </SidePanel>
  );
}
