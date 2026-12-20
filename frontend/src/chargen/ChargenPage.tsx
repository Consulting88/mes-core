// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import { normalizeDecimal } from "../api/forms";
import type { Abweichung, Charge, ChargenKnoten, Material, Page, Pruefstand } from "../api/types";
import { formatMenge } from "../auftraege/format";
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
import { ABWEICHUNGEN_URL, AbweichungMelden } from "../qualitaet/AbweichungMelden";
import { AbweichungDetail } from "../qualitaet/AbweichungenTab";
import { PruefstandAnzeige } from "../qualitaet/PruefstandAnzeige";
import { PruefungFormular } from "../qualitaet/PruefungFormular";
import { istZahl } from "../terminal/toleranz";

const URL = "/api/v1/chargen";
const LIMIT = 50;

export function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  return <Badge tone={status === "frei" ? "ok" : "bad"}>{t(`chargen.status.${status}`)}</Badge>;
}

export function ChargenPage() {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const canAnlegen = useCan("stammdaten.pflegen");
  const [suche, setSuche] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [neu, setNeu] = useState(false);
  const [offen, setOffen] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["chargen", { suche, status, offset }],
    queryFn: () =>
      api.get<Page<Charge>>(URL, {
        suche: suche || undefined,
        status: status || undefined,
        limit: LIMIT,
        offset,
      }),
    placeholderData: keepPreviousData,
  });

  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("chargen.title")}</h1>
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("stammdaten.suche")}>
          <input
            className={`${inputClass} w-64`}
            value={suche}
            placeholder={t("chargen.suchePlatzhalter")}
            onChange={(e) => {
              setSuche(e.target.value);
              setOffset(0);
            }}
          />
        </Field>
        <Field label={t("stammdaten.status")}>
          <select
            className={inputClass}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setOffset(0);
            }}
          >
            <option value="">{t("auftraege.alle")}</option>
            <option value="gesperrt">{t("chargen.status.gesperrt")}</option>
            <option value="frei">{t("chargen.status.frei")}</option>
          </select>
        </Field>
        {canAnlegen && (
          <Button variant="primary" className="ml-auto" onClick={() => setNeu(true)}>
            {t("chargen.wareneingang")}
          </Button>
        )}
      </div>
      <ErrorBanner error={list.error} />
      <Card>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-slate-200 text-left text-xs uppercase tracking-wide text-slate-500">
              <th className="px-4 py-3">{t("chargen.chargennr")}</th>
              <th className="px-4 py-3">{t("stammdaten.rezepturen.material")}</th>
              <th className="px-4 py-3 text-right">{t("chargen.bestand")}</th>
              <th className="px-4 py-3">{t("chargen.verfall")}</th>
              <th className="px-4 py-3">{t("chargen.herkunft")}</th>
              <th className="px-4 py-3">{t("stammdaten.status")}</th>
            </tr>
          </thead>
          <tbody>
            {list.data?.items.map((c) => (
              <tr
                key={c.id}
                className="cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50"
                onClick={() => setOffen(c.id)}
              >
                <td className="px-4 py-3 font-mono font-semibold">
                  <button type="button" className="hover:underline" onClick={() => setOffen(c.id)}>
                    {c.chargennr}
                  </button>
                </td>
                <td className="px-4 py-3">
                  <span className="block">{c.material_bezeichnung}</span>
                  <span className="block text-xs text-slate-500">{c.material_nummer}</span>
                </td>
                <td className="px-4 py-3 text-right tabular-nums">
                  {formatMenge(c.menge, i18n.language)} {c.einheit}
                </td>
                <td className="px-4 py-3">
                  {c.verfall ? new Date(c.verfall).toLocaleDateString(i18n.language) : "–"}
                </td>
                <td className="px-4 py-3 text-xs">
                  {c.erp_nr ? t("chargen.ausAuftrag", { nr: c.erp_nr }) : t("chargen.zugekauft")}
                </td>
                <td className="px-4 py-3">
                  <span className="flex flex-wrap gap-1">
                    <StatusBadge status={c.status} />
                    {c.offene_abweichungen > 0 && (
                      <Badge tone="warn">
                        ⚠ {t("qm.abw.offenKurz", { count: c.offene_abweichungen })}
                      </Badge>
                    )}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.data?.items.length === 0 && <Empty>{t("chargen.leer")}</Empty>}
      </Card>
      {list.data && list.data.total > LIMIT && (
        <div className="flex items-center gap-3 text-sm">
          <Button disabled={offset === 0} onClick={() => setOffset(offset - LIMIT)}>
            ←
          </Button>
          <span>
            {offset + 1}–{Math.min(offset + LIMIT, list.data.total)} / {list.data.total}
          </span>
          <Button
            disabled={offset + LIMIT >= list.data.total}
            onClick={() => setOffset(offset + LIMIT)}
          >
            →
          </Button>
        </div>
      )}
      {neu && <Wareneingang onClose={() => setNeu(false)} />}
      {offen && <ChargeDetail chargeId={offen} onOpen={setOffen} onClose={() => setOffen(null)} />}
    </section>
  );
}

function Wareneingang({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const materialien = useQuery({
    queryKey: ["materialien", "chargenpflichtig"],
    queryFn: () => api.get<Page<Material>>("/api/v1/materialien", { aktiv: true, limit: 200 }),
    select: (seite) => seite.items.filter((m) => m.chargenpflichtig),
  });
  const [materialId, setMaterialId] = useState("");
  const [chargennr, setChargennr] = useState("");
  const [menge, setMenge] = useState("");
  const [verfall, setVerfall] = useState("");
  const anlegen = useMutation({
    mutationFn: () =>
      api.post<Charge>(URL, {
        material_id: materialId,
        chargennr: chargennr.trim(),
        menge: normalizeDecimal(menge),
        verfall: verfall || null,
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["chargen"] });
      onClose();
    },
  });

  return (
    <SidePanel title={t("chargen.wareneingang")} onClose={onClose}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          anlegen.mutate();
        }}
      >
        <p className="text-sm text-slate-600">{t("chargen.wareneingangHinweis")}</p>
        <Field label={t("stammdaten.rezepturen.material")}>
          <select
            className={inputClass}
            value={materialId}
            onChange={(e) => setMaterialId(e.target.value)}
          >
            <option value="">–</option>
            {materialien.data?.map((m) => (
              <option key={m.id} value={m.id}>
                {m.nummer} · {m.bezeichnung}
              </option>
            ))}
          </select>
        </Field>
        <Field label={t("chargen.chargennr")}>
          <input
            className={`${inputClass} font-mono`}
            value={chargennr}
            onChange={(e) => setChargennr(e.target.value)}
          />
        </Field>
        <Field label={t("chargen.menge")}>
          <input
            inputMode="decimal"
            className={`${inputClass} text-right`}
            value={menge}
            onChange={(e) => setMenge(e.target.value)}
          />
        </Field>
        <Field label={t("chargen.verfall")}>
          <input
            type="date"
            className={inputClass}
            value={verfall}
            onChange={(e) => setVerfall(e.target.value)}
          />
        </Field>
        <ErrorBanner error={anlegen.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t("common.abbrechen")}</Button>
          <Button
            type="submit"
            variant="primary"
            disabled={!materialId || !chargennr.trim() || !istZahl(menge) || anlegen.isPending}
          >
            {t("common.speichern")}
          </Button>
        </div>
      </form>
    </SidePanel>
  );
}

type Richtung = "rueckwaerts" | "vorwaerts";

function ChargeDetail({
  chargeId,
  onOpen,
  onClose,
}: {
  chargeId: string;
  onOpen: (id: string) => void;
  onClose: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const canStatus = useCan("charge.status_setzen");
  const canPruefen = useCan("pruefung.erfassen");
  const canMelden = useCan("abweichung.melden");
  const [melden, setMelden] = useState(false);
  const [abweichungId, setAbweichungId] = useState<string | null>(null);
  const [richtung, setRichtung] = useState<Richtung>("rueckwaerts");
  const [aktion, setAktion] = useState<"frei" | "gesperrt" | "rueckruf" | null>(null);
  const [kommentar, setKommentar] = useState("");
  const [sonderfreigabe, setSonderfreigabe] = useState(false);
  const [pruefen, setPruefen] = useState(false);
  const charge = useQuery({
    queryKey: ["charge", chargeId],
    queryFn: () => api.get<Charge>(`${URL}/${chargeId}`),
  });
  const pruefstand = useQuery({
    queryKey: ["charge", chargeId, "pruefungen"],
    queryFn: () => api.get<Pruefstand>(`${URL}/${chargeId}/pruefungen`),
  });
  const offeneAbweichungen = (charge.data?.offene_abweichungen ?? 0) > 0;
  const abweichungen = useQuery({
    queryKey: ["charge", chargeId, "abweichungen"],
    queryFn: () =>
      api.get<Page<Abweichung>>(ABWEICHUNGEN_URL, { charge_id: chargeId, offen: true }),
    enabled: offeneAbweichungen,
  });
  const baum = useQuery({
    queryKey: ["charge", chargeId, richtung],
    queryFn: () => api.get<ChargenKnoten[]>(`${URL}/${chargeId}/${richtung}`),
  });
  const ausfuehren = useMutation({
    mutationFn: (): Promise<unknown> => {
      const c = charge.data;
      if (!c) throw new Error("Charge nicht geladen");
      return aktion === "rueckruf"
        ? api.post<Charge[]>(`${URL}/${c.id}/rueckruf`, { kommentar })
        : api.post<Charge>(
            `${URL}/${c.id}/status`,
            { status: aktion, kommentar, ...(sonderfreigabe ? { sonderfreigabe: true } : {}) },
            c.version,
          );
    },
    onSuccess: async () => {
      setAktion(null);
      setKommentar("");
      setSonderfreigabe(false);
      await queryClient.invalidateQueries({ queryKey: ["chargen"] });
      await queryClient.invalidateQueries({ queryKey: ["charge"] });
    },
  });
  const c = charge.data;
  const stand = pruefstand.data;
  const pruefUrl =
    stand?.anlass === "fertigung" && stand.auftrag_id
      ? `/api/v1/auftraege/${stand.auftrag_id}/pruefungen`
      : `${URL}/${chargeId}/pruefungen`;
  const fehlend = aktion === "frei" ? (stand?.faellig ?? 0) : 0;
  const herkunft = useQuery({
    queryKey: ["charge", chargeId, "rueckwaerts"],
    queryFn: () => api.get<ChargenKnoten[]>(`${URL}/${chargeId}/rueckwaerts`),
    enabled: aktion === "frei",
  });
  // Das Backend prüft dasselbe; hier nur, damit die Sonderfreigabe angeboten wird.
  const vorstufen =
    aktion === "frei"
      ? [
          ...new Set(
            (herkunft.data ?? [])
              .filter(
                (k) =>
                  k.ebene > 0 &&
                  (k.charge.status === "gesperrt" || k.charge.offene_abweichungen > 0),
              )
              .map((k) => k.charge.chargennr),
          ),
        ]
      : [];
  const nioFreigabe = aktion === "frei" && Boolean(stand?.nio);
  const nurSonderfreigabe = nioFreigabe || vorstufen.length > 0;

  return (
    <SidePanel title={c ? t("chargen.detailTitel", { nr: c.chargennr }) : "…"} onClose={onClose}>
      <ErrorBanner error={charge.error} />
      {c && (
        <div className="flex flex-col gap-4">
          <dl className="grid grid-cols-2 gap-2 text-sm">
            <dt className="text-slate-500">{t("stammdaten.rezepturen.material")}</dt>
            <dd>
              {c.material_nummer} · {c.material_bezeichnung}
            </dd>
            <dt className="text-slate-500">{t("chargen.bestand")}</dt>
            <dd className="tabular-nums">
              {formatMenge(c.menge, i18n.language)} {c.einheit}
            </dd>
            <dt className="text-slate-500">{t("stammdaten.status")}</dt>
            <dd>
              <StatusBadge status={c.status} />
            </dd>
            <dt className="text-slate-500">{t("chargen.herkunft")}</dt>
            <dd>{c.erp_nr ? t("chargen.ausAuftrag", { nr: c.erp_nr }) : t("chargen.zugekauft")}</dd>
          </dl>

          {offeneAbweichungen && (
            <div
              role="alert"
              className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
            >
              <p className="font-semibold">
                ⚠ {t("qm.abw.offeneSperren", { count: c.offene_abweichungen })}
              </p>
              <ul className="mt-1">
                {abweichungen.data?.items.map((a) => (
                  <li key={a.id}>
                    <button
                      type="button"
                      className="text-left hover:underline"
                      onClick={() => setAbweichungId(a.id)}
                    >
                      <span className="font-mono font-semibold">{a.nummer}</span> {a.titel}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <ErrorBanner error={pruefstand.error} />
          {stand && (stand.plan || stand.pruefungen.length > 0) && (
            <div className="rounded-lg border border-slate-200 p-3">
              <PruefstandAnzeige
                stand={stand}
                aktion={
                  canPruefen &&
                  stand.plan &&
                  c.status !== "verbraucht" &&
                  !pruefen && (
                    <Button
                      variant={stand.faellig > 0 ? "primary" : undefined}
                      onClick={() => setPruefen(true)}
                    >
                      {t("qm.pruefungErfassen")}
                    </Button>
                  )
                }
              />
              {pruefen && stand.plan && (
                <div className="mt-3 border-t border-slate-200 pt-3">
                  <PruefungFormular
                    plan={stand.plan}
                    url={pruefUrl}
                    onErfasst={(neu) => {
                      queryClient.setQueryData(["charge", chargeId, "pruefungen"], neu);
                      setPruefen(false);
                      // Ein n. i. O. kann die Charge gesperrt haben.
                      void queryClient.invalidateQueries({ queryKey: ["chargen"] });
                      void queryClient.invalidateQueries({ queryKey: ["charge", chargeId] });
                    }}
                    onAbbrechen={() => setPruefen(false)}
                  />
                </div>
              )}
            </div>
          )}

          {canStatus && (
            <div className="flex flex-wrap gap-2">
              {c.status === "gesperrt" ? (
                <Button variant="ok" onClick={() => setAktion("frei")}>
                  {t("chargen.freigeben")}
                </Button>
              ) : (
                <Button variant="warn" onClick={() => setAktion("gesperrt")}>
                  {t("chargen.sperren")}
                </Button>
              )}
              <Button variant="danger" onClick={() => setAktion("rueckruf")}>
                {t("chargen.rueckruf")}
              </Button>
            </div>
          )}
          {canMelden && !melden && (
            <div>
              <Button variant="warn" onClick={() => setMelden(true)}>
                {t("qm.abw.melden")}
              </Button>
            </div>
          )}
          {melden && (
            <div className="rounded-lg border border-slate-200 p-3">
              <AbweichungMelden
                bezug={{ lot_id: c.id }}
                onGemeldet={() => {
                  setMelden(false);
                  void queryClient.invalidateQueries({ queryKey: ["chargen"] });
                  void queryClient.invalidateQueries({ queryKey: ["charge", chargeId] });
                  void queryClient.invalidateQueries({ queryKey: ["abweichungen"] });
                }}
                onAbbrechen={() => setMelden(false)}
              />
            </div>
          )}
          {aktion && (
            <form
              className="flex flex-col gap-2 rounded-lg border border-slate-200 p-3"
              onSubmit={(e) => {
                e.preventDefault();
                ausfuehren.mutate();
              }}
            >
              <p className="text-sm font-semibold">
                {aktion === "rueckruf" ? t("chargen.rueckrufFrage") : t(`chargen.frage.${aktion}`)}
              </p>
              {aktion === "frei" && offeneAbweichungen && (
                <p role="alert" className="text-sm font-medium text-amber-800">
                  {t("qm.abw.offeneSperren", { count: c.offene_abweichungen })}
                </p>
              )}
              {fehlend > 0 && (
                <p role="alert" className="text-sm font-medium text-amber-800">
                  {t("chargen.pruefungFehlt", { count: fehlend })}
                </p>
              )}
              {vorstufen.length > 0 && (
                <p role="alert" className="text-sm font-medium text-red-800">
                  {t("chargen.vorstufenGesperrt", { chargen: vorstufen.join(", ") })}
                </p>
              )}
              {nurSonderfreigabe && (
                <label className="flex items-start gap-2 rounded-lg bg-red-50 p-2 text-sm text-red-900">
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={sonderfreigabe}
                    onChange={(e) => setSonderfreigabe(e.target.checked)}
                  />
                  <span>
                    <span className="block font-semibold">{t("chargen.sonderfreigabe")}</span>
                    {nioFreigabe
                      ? t("chargen.sonderfreigabeHinweis")
                      : t("chargen.sonderfreigabeVorstufe")}
                  </span>
                </label>
              )}
              <Field label={t("chargen.begruendung")}>
                <textarea
                  rows={2}
                  className={inputClass}
                  value={kommentar}
                  onChange={(e) => setKommentar(e.target.value)}
                />
              </Field>
              <ErrorBanner error={ausfuehren.error} />
              <div className="flex justify-end gap-2">
                <Button
                  onClick={() => {
                    setAktion(null);
                    setSonderfreigabe(false);
                  }}
                >
                  {t("common.abbrechen")}
                </Button>
                <Button
                  type="submit"
                  variant={aktion === "frei" ? "ok" : "danger"}
                  disabled={
                    !kommentar.trim() ||
                    fehlend > 0 ||
                    (aktion === "frei" && offeneAbweichungen) ||
                    (nurSonderfreigabe && !sonderfreigabe) ||
                    (aktion === "frei" && herkunft.isPending) ||
                    ausfuehren.isPending
                  }
                >
                  {t("chargen.bestaetigen")}
                </Button>
              </div>
            </form>
          )}

          <div className="flex gap-1 border-b border-slate-200" role="tablist">
            {(["rueckwaerts", "vorwaerts"] as const).map((r) => (
              <button
                key={r}
                type="button"
                role="tab"
                aria-selected={richtung === r}
                onClick={() => setRichtung(r)}
                className={`-mb-px border-b-[3px] px-3 py-2 text-sm font-semibold ${
                  richtung === r
                    ? "border-blue-600 text-blue-700"
                    : "border-transparent text-slate-500"
                }`}
              >
                {t(`chargen.${r}`)}
              </button>
            ))}
          </div>
          <ErrorBanner error={baum.error} />
          {baum.data && baum.data.length <= 1 && <Empty>{t(`chargen.leer_${richtung}`)}</Empty>}
          {abweichungId && (
            <AbweichungDetail id={abweichungId} onClose={() => setAbweichungId(null)} />
          )}
          {baum.data && baum.data.length > 1 && (
            <ul role="tree" aria-label={t(`chargen.${richtung}`)} className="text-sm">
              <Zweig knoten={baum.data} ueber={c.id} tiefe={0} onOpen={onOpen} />
            </ul>
          )}
        </div>
      )}
    </SidePanel>
  );
}

function Zweig({
  knoten,
  ueber,
  tiefe,
  onOpen,
}: {
  knoten: ChargenKnoten[];
  ueber: string;
  tiefe: number;
  onOpen: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const kinder = knoten.filter((k) => k.ueber === ueber && k.ebene === tiefe + 1);
  return (
    <>
      {kinder.map((k) => (
        <li
          key={`${k.ueber}-${k.charge.id}-${k.erp_nr}`}
          role="treeitem"
          aria-label={k.charge.chargennr}
        >
          <div
            className="flex flex-wrap items-center gap-2 border-l-2 border-slate-200 py-1.5 pl-3"
            style={{ marginLeft: `${tiefe * 20}px` }}
          >
            <button
              type="button"
              className="font-mono font-semibold hover:underline"
              onClick={() => onOpen(k.charge.id)}
            >
              {k.charge.chargennr}
            </button>
            <span className="text-slate-600">{k.charge.material_bezeichnung}</span>
            {k.menge && (
              <span className="tabular-nums text-slate-500">
                {formatMenge(k.menge, i18n.language)} {k.charge.einheit}
              </span>
            )}
            {k.erp_nr && (
              <span className="text-xs text-slate-500">
                {t("chargen.imAuftrag", { nr: k.erp_nr })}
              </span>
            )}
            <StatusBadge status={k.charge.status} />
          </div>
          <ul role="group">
            <Zweig knoten={knoten} ueber={k.charge.id} tiefe={tiefe + 1} onOpen={onOpen} />
          </ul>
        </li>
      ))}
    </>
  );
}
