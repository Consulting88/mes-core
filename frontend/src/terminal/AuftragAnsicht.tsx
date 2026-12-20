// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError, useApi } from "../api/client";
import { eingabeZahl, normalizeDecimal } from "../api/forms";
import type {
  Ausfuehrung,
  AuftragStatus,
  ChargenPosition,
  Equipment,
  Pruefstand,
  Schritt,
  Sollparameter,
  TagWert,
} from "../api/types";
import { STATUS_TONE } from "../auftraege/format";
import { useCan } from "../auth/me";
import { Badge, Button, Card, ErrorBanner, inputClass } from "../components/ui";
import { AbweichungMelden } from "../qualitaet/AbweichungMelden";
import { PruefstandAnzeige } from "../qualitaet/PruefstandAnzeige";
import { PruefungFormular } from "../qualitaet/PruefungFormular";
import {
  BeendenDialog,
  ChargeDialog,
  MengeDialog,
  TerminalDialog,
  UnterbrechenDialog,
} from "./Dialoge";
import { AKTUALISIERUNG_MS } from "./TerminalPage";
import { ausserhalbToleranz, formatZahl, istZahl, toleranzText } from "./toleranz";

type Dialog = "menge" | "unterbrechen" | "beenden" | "abweichung" | null;

/** Live-Messwerte (Waage) schneller als der Rest des Terminals. */
const LIVE_MS = 2_000;

export function AuftragAnsicht({
  auftragId,
  linie,
  onZurueck,
  onFertig,
}: {
  auftragId: string;
  linie: Equipment;
  onZurueck?: () => void;
  onFertig: () => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [schrittNr, setSchrittNr] = useState<number | null>(null);
  const [position, setPosition] = useState<ChargenPosition | null>(null);
  const [gemeldet, setGemeldet] = useState<string | null>(null);
  const darfMelden = useCan("abweichung.melden");
  const key = ["terminal", "ausfuehrung", auftragId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => api.get<Ausfuehrung>(`/api/v1/auftraege/${auftragId}/ausfuehrung`),
    refetchInterval: AKTUALISIERUNG_MS,
  });

  const uebernehmen = (neu: Ausfuehrung) => {
    queryClient.setQueryData(key, neu);
    void queryClient.invalidateQueries({ queryKey: ["terminal", linie.id, "auftraege"] });
    // Gutmenge und Status bestimmen, wie viele Prüfungen fällig sind.
    void queryClient.invalidateQueries({ queryKey: ["terminal", "pruefungen", auftragId] });
  };
  const aktion = useMutation({
    mutationFn: (art: "starten" | "fortsetzen") => {
      const a = query.data?.auftrag;
      if (!a) throw new Error("Auftrag nicht geladen");
      return api.post<Ausfuehrung>(
        `/api/v1/auftraege/${a.id}/${art}`,
        art === "starten" ? { equipment_id: a.equipment_id ?? linie.id } : undefined,
        a.version,
      );
    },
    onSuccess: uebernehmen,
  });

  const a = query.data;
  if (!a) return <ErrorBanner error={query.error} />;
  const { auftrag } = a;
  const laeuft = auftrag.status === "laufend";
  const unterbrochen = auftrag.status === "unterbrochen";
  const aktuell = a.schritte.find((s) => !s.quittung) ?? a.schritte.at(-1);
  const gewaehlt = a.schritte.find((s) => s.nr === schrittNr) ?? aktuell;
  const fortschritt = Math.min(100, (Number(a.istmenge) / Number(auftrag.sollmenge)) * 100);
  const offenerStillstand = a.stillstaende.find((s) => !s.ende);
  const zahl = (w: string) => formatZahl(w, i18n.language);

  return (
    <div className="flex flex-col gap-4">
      <ErrorBanner
        error={query.error ?? aktion.error}
        onReload={() => queryClient.invalidateQueries({ queryKey: key })}
      />
      <Card className="flex flex-wrap items-start gap-6 p-5">
        <div className="min-w-64 flex-1">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            {t("terminal.auftrag")} {auftrag.erp_nr} ·{" "}
            {t("stammdaten.rezepturen.version", { nr: auftrag.rezeptur_version_nr })}
          </p>
          <h2 className="mt-1 text-2xl font-bold">{auftrag.material_bezeichnung}</h2>
          <div className="mt-3 h-3 overflow-hidden rounded-full bg-slate-200">
            <div className="h-full rounded-full bg-blue-600" style={{ width: `${fortschritt}%` }} />
          </div>
        </div>
        <Kennzahl
          label={t("terminal.istSoll")}
          wert={`${zahl(a.istmenge)} / ${zahl(auftrag.sollmenge)} ${auftrag.einheit}`}
        />
        <Kennzahl
          label={t("terminal.ausschuss")}
          wert={`${zahl(a.ausschuss)} ${auftrag.einheit}`}
        />
        <Kennzahl
          label={t("terminal.laufzeit")}
          wert={<Laufzeit start={a.start} ende={a.ende} />}
        />
        <Badge tone={STATUS_TONE[auftrag.status]}>{t(`auftraege.status.${auftrag.status}`)}</Badge>
      </Card>

      {offenerStillstand && (
        <div className="rounded-xl border-2 border-amber-300 bg-amber-50 p-4 text-lg text-amber-900">
          ⏸ {t("terminal.stillstandSeit", { grund: offenerStillstand.grund_bezeichnung })}{" "}
          <Laufzeit start={offenerStillstand.beginn} ende={null} />
          {offenerStillstand.kommentar && ` – ${offenerStillstand.kommentar}`}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[300px_1fr_260px]">
        <Card className="flex flex-col gap-1 p-2">
          <p className="px-2 pt-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
            {t("stammdaten.rezepturen.schritte")}
          </p>
          {a.schritte.map((s) => (
            <button
              key={s.nr}
              type="button"
              onClick={() => setSchrittNr(s.nr)}
              className={`flex items-center gap-3 rounded-lg p-3 text-left ${
                gewaehlt?.nr === s.nr
                  ? "bg-blue-50 outline-solid outline-2 outline-blue-600"
                  : "hover:bg-slate-50"
              }`}
            >
              <span
                className={`grid h-9 w-9 shrink-0 place-items-center rounded-full text-sm font-bold ${
                  s.quittung
                    ? s.quittung.abweichung
                      ? "bg-amber-500 text-white"
                      : "bg-emerald-600 text-white"
                    : "bg-slate-200 text-slate-700"
                }`}
              >
                {s.quittung ? "✓" : s.nr}
              </span>
              <span>
                <span className="block font-semibold">{s.bezeichnung}</span>
                <span className="block text-xs text-slate-500">
                  {s.quittung
                    ? t("terminal.quittiertVon", { benutzer: s.quittung.benutzer })
                    : s.quittierpflicht
                      ? t("terminal.pflicht")
                      : t("terminal.optional")}
                </span>
              </span>
            </button>
          ))}
        </Card>

        {gewaehlt ? (
          <SchrittPanel
            key={`${gewaehlt.nr}-${gewaehlt.quittung ? "q" : "o"}`}
            auftragId={auftrag.id}
            schritt={gewaehlt}
            aktiv={laeuft}
            onQuittiert={uebernehmen}
          />
        ) : (
          <Card className="p-5 text-slate-500">{t("terminal.keineSchritte")}</Card>
        )}

        <Card className="flex flex-col gap-3 p-4">
          <h3 className="font-semibold">{t("terminal.aktionen")}</h3>
          {auftrag.status === "freigegeben" && (
            <Button
              variant="ok"
              className="py-4 text-lg"
              disabled={aktion.isPending}
              onClick={() => aktion.mutate("starten")}
            >
              ▶ {t("terminal.starten")}
            </Button>
          )}
          {unterbrochen && (
            <Button
              variant="ok"
              className="py-4 text-lg"
              disabled={aktion.isPending}
              onClick={() => aktion.mutate("fortsetzen")}
            >
              ▶ {t("terminal.fortsetzen")}
            </Button>
          )}
          {(laeuft || unterbrochen) && (
            <Button className="py-4 text-lg" onClick={() => setDialog("menge")}>
              {t("terminal.mengeBuchen")}
            </Button>
          )}
          {laeuft && (
            <>
              <Button
                variant="warn"
                className="py-4 text-lg"
                onClick={() => setDialog("unterbrechen")}
              >
                ⏸ {t("terminal.unterbrechen")}
              </Button>
              <Button
                variant="primary"
                className="py-4 text-lg"
                onClick={() => setDialog("beenden")}
              >
                {t("terminal.beenden")}
              </Button>
            </>
          )}
          {darfMelden && (
            <Button
              variant="warn"
              className="py-3 text-lg"
              onClick={() => {
                setGemeldet(null);
                setDialog("abweichung");
              }}
            >
              ⚠ {t("qm.abw.melden")}
            </Button>
          )}
          {gemeldet && (
            <p role="status" className="text-sm font-medium text-emerald-800">
              {t("qm.abw.gemeldet", { nummer: gemeldet })}
            </p>
          )}
          {onZurueck && (
            <Button className="py-3" onClick={onZurueck}>
              ← {t("terminal.zurueck")}
            </Button>
          )}
          {auftrag.status === "beendet" && (
            <Button variant="primary" className="py-4 text-lg" onClick={onFertig}>
              {t("terminal.naechsterAuftrag")}
            </Button>
          )}
        </Card>
      </div>

      <PruefKarte auftragId={auftrag.id} status={auftrag.status} />

      {a.chargen.positionen.some((p) => p.chargenpflichtig) && (
        <ChargenKarte ausfuehrung={a} aktiv={laeuft || unterbrochen} onBuchen={setPosition} />
      )}

      {position && (
        <ChargeDialog
          ausfuehrung={a}
          position={position}
          onClose={() => setPosition(null)}
          onGebucht={(neu) => {
            uebernehmen(neu);
            setPosition(null);
          }}
        />
      )}
      {dialog === "menge" && (
        <MengeDialog
          ausfuehrung={a}
          onClose={() => setDialog(null)}
          onGebucht={(neu) => {
            uebernehmen(neu);
            setDialog(null);
          }}
        />
      )}
      {dialog === "unterbrechen" && (
        <UnterbrechenDialog
          ausfuehrung={a}
          onClose={() => setDialog(null)}
          onFertig={(neu) => {
            uebernehmen(neu);
            setDialog(null);
          }}
        />
      )}
      {dialog === "abweichung" && (
        <TerminalDialog titel={t("qm.abw.melden")} onClose={() => setDialog(null)}>
          <AbweichungMelden
            bezug={{ job_order_id: auftrag.id, equipment_id: auftrag.equipment_id ?? linie.id }}
            gross
            onGemeldet={(neu) => {
              setGemeldet(neu.nummer);
              setDialog(null);
            }}
            onAbbrechen={() => setDialog(null)}
          />
        </TerminalDialog>
      )}
      {dialog === "beenden" && (
        <BeendenDialog
          ausfuehrung={a}
          onClose={() => setDialog(null)}
          onFertig={(neu) => {
            uebernehmen(neu);
            setDialog(null);
          }}
        />
      )}
    </div>
  );
}

function Kennzahl({ label, wert }: { label: string; wert: React.ReactNode }) {
  return (
    <div className="min-w-36 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="text-xl font-bold tabular-nums">{wert}</p>
    </div>
  );
}

function Laufzeit({ start, ende }: { start: string | null; ende: string | null }) {
  const [jetzt, setJetzt] = useState(() => Date.now());
  useEffect(() => {
    if (ende) return;
    const timer = window.setInterval(() => setJetzt(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, [ende]);
  if (!start) return <>–</>;
  const minuten = Math.max(
    0,
    Math.floor(((ende ? new Date(ende).getTime() : jetzt) - new Date(start).getTime()) / 60_000),
  );
  return (
    <span className="tabular-nums">
      {Math.floor(minuten / 60)}:{String(minuten % 60).padStart(2, "0")} h
    </span>
  );
}

function SchrittPanel({
  auftragId,
  schritt,
  aktiv,
  onQuittiert,
}: {
  auftragId: string;
  schritt: Schritt;
  aktiv: boolean;
  onQuittiert: (neu: Ausfuehrung) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [werte, setWerte] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      schritt.sollparameter.map((p) => [
        p.name,
        eingabeZahl(schritt.quittung?.istwerte[p.name] ?? p.sollwert),
      ]),
    ),
  );
  const [kommentar, setKommentar] = useState(schritt.quittung?.kommentar ?? "");
  const [uebernommen, setUebernommen] = useState<Set<string>>(new Set());
  const herkunft = schritt.quittung?.herkunft ?? {};
  const quittiert = Boolean(schritt.quittung);
  const abweichend = schritt.sollparameter.filter((p) =>
    ausserhalbToleranz(p, werte[p.name] ?? ""),
  );
  const ungueltig = schritt.sollparameter.some((p) => !istZahl(werte[p.name] ?? ""));
  const kommentarFehlt = abweichend.length > 0 && !kommentar.trim();

  const quittieren = useMutation({
    mutationFn: () =>
      api.post<Ausfuehrung>(`/api/v1/auftraege/${auftragId}/schritte/${schritt.nr}/quittieren`, {
        istwerte: Object.fromEntries(
          Object.entries(werte).map(([k, v]) => [k, normalizeDecimal(v)]),
        ),
        kommentar,
        uebernommen: [...uebernommen],
      }),
    onSuccess: onQuittiert,
    // Passt der übernommene Wert nicht mehr zur Waage, neu übernehmen lassen.
    onError: (error) => {
      if (error instanceof ApiError && error.errors.some((e) => e.feld === "uebernommen")) {
        setUebernommen(new Set());
      }
    },
  });

  return (
    <Card className="flex flex-col gap-4 p-5">
      <div>
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          {t("terminal.schritt", { nr: schritt.nr })}
          {schritt.quittierpflicht && ` · ${t("terminal.pflicht")}`}
        </p>
        <h3 className="mt-1 text-2xl font-bold">{schritt.bezeichnung}</h3>
        {schritt.anweisung && <p className="mt-2 text-lg text-slate-700">{schritt.anweisung}</p>}
      </div>

      {schritt.sollparameter.length > 0 && (
        <div className="flex flex-col gap-3">
          {schritt.sollparameter.map((p) => {
            const ausserhalb = ausserhalbToleranz(p, werte[p.name] ?? "");
            return (
              <label
                key={p.name}
                className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1"
              >
                <span className="text-lg font-semibold">{p.name}</span>
                <span className="row-span-2 flex items-center gap-2">
                  <input
                    inputMode="decimal"
                    aria-label={p.name}
                    aria-invalid={ausserhalb}
                    disabled={quittiert || !aktiv}
                    className={`${inputClass} w-36 py-3 text-right text-2xl font-bold ${
                      ausserhalb ? "border-red-500 bg-red-50 text-red-800" : ""
                    }`}
                    value={werte[p.name] ?? ""}
                    onChange={(e) => {
                      setWerte({ ...werte, [p.name]: e.target.value });
                      // Von Hand geändert: nicht mehr als Messwert belegt.
                      setUebernommen((alt) => new Set([...alt].filter((n) => n !== p.name)));
                    }}
                  />
                  <span className="w-14 text-lg text-slate-600">{p.einheit}</span>
                </span>
                <span
                  className={`text-sm ${ausserhalb ? "font-semibold text-red-700" : "text-slate-500"}`}
                >
                  {t("terminal.soll")} {formatZahl(p.sollwert, i18n.language)} {p.einheit}
                  {toleranzText(p, i18n.language) &&
                    ` · ${t("terminal.toleranz")} ${toleranzText(p, i18n.language)}`}
                </span>
                {p.quelle && !quittiert && (
                  <LiveQuelle
                    param={p}
                    aktiv={aktiv}
                    uebernommen={uebernommen.has(p.name)}
                    onUebernehmen={(wert) => {
                      setWerte((alt) => ({
                        ...alt,
                        [p.name]: eingabeZahl(Number(Number(wert).toFixed(6))),
                      }));
                      setUebernommen((alt) => new Set(alt).add(p.name));
                    }}
                  />
                )}
                {herkunft[p.name] && (
                  <span className="col-span-2 text-sm text-emerald-700">
                    ⚖ {t("terminal.vonQuelle", { quelle: herkunft[p.name]?.quelle })}
                  </span>
                )}
              </label>
            );
          })}
        </div>
      )}

      {(abweichend.length > 0 || (quittiert && kommentar)) && (
        <label className="flex flex-col gap-1">
          <span className={`font-semibold ${kommentarFehlt ? "text-red-700" : ""}`}>
            {quittiert ? t("terminal.kommentar") : t("terminal.abweichungBegruenden")}
          </span>
          <textarea
            rows={2}
            disabled={quittiert}
            className={`${inputClass} text-lg`}
            value={kommentar}
            onChange={(e) => setKommentar(e.target.value)}
          />
        </label>
      )}

      <ErrorBanner error={quittieren.error} />
      {quittiert && schritt.quittung ? (
        <p className="rounded-lg bg-emerald-50 p-3 text-emerald-900">
          ✓{" "}
          {t("terminal.quittiertAm", {
            benutzer: schritt.quittung.benutzer,
            zeit: new Date(schritt.quittung.quittiert_am).toLocaleTimeString(i18n.language, {
              hour: "2-digit",
              minute: "2-digit",
            }),
          })}
          {schritt.quittung.abweichung && ` · ${t("terminal.mitAbweichung")}`}
        </p>
      ) : (
        <Button
          variant="ok"
          className="py-4 text-lg"
          disabled={!aktiv || ungueltig || kommentarFehlt || quittieren.isPending}
          onClick={() => quittieren.mutate()}
        >
          ✓ {t("terminal.quittieren")}
        </Button>
      )}
      {!aktiv && !quittiert && (
        <p className="text-sm text-slate-500">{t("terminal.erstStarten")}</p>
      )}
    </Card>
  );
}

/** Messwert ist zu alt, um ihn zu übernehmen (Backend prüft dasselbe mit 60 s). */
const MAX_ALTER_MS = 60_000;

/**
 * Ist der Messwert jünger als MAX_ALTER_MS? Beim Abruf zählt das Alter zum Abrufzeitpunkt,
 * danach kippt ein Zeitgeber die Anzeige genau beim Ablauf – auch ohne neue Daten.
 */
function useFrisch(zeitMs: number | null, abgerufenMs: number): boolean {
  const [abgelaufen, setAbgelaufen] = useState<number | null>(null);
  useEffect(() => {
    if (zeitMs == null) return;
    const rest = zeitMs + MAX_ALTER_MS - Date.now();
    const timer = window.setTimeout(() => setAbgelaufen(zeitMs), Math.max(rest, 0));
    return () => window.clearTimeout(timer);
  }, [zeitMs]);
  if (zeitMs == null || Number.isNaN(zeitMs)) return false;
  return abgelaufen !== zeitMs && abgerufenMs - zeitMs < MAX_ALTER_MS;
}

function LiveQuelle({
  param,
  aktiv,
  uebernommen,
  onUebernehmen,
}: {
  param: Sollparameter;
  aktiv: boolean;
  uebernommen: boolean;
  onUebernehmen: (wert: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const live = useQuery({
    queryKey: ["tag", param.quelle],
    queryFn: () => api.get<TagWert>("/api/v1/tags/aktuell", { pfad: param.quelle ?? "" }),
    refetchInterval: LIVE_MS,
    retry: false,
  });
  const w = live.data;
  const frisch = useFrisch(w ? new Date(w.zeit).getTime() : null, live.dataUpdatedAt);
  const stabil = w?.qualitaet === "good" && w.wert != null && frisch;
  const status = !w
    ? t("terminal.keinMesswert")
    : !frisch
      ? t("terminal.messwertAlt")
      : w.qualitaet === "good"
        ? t("terminal.stabil")
        : t("terminal.inBewegung");

  return (
    <span className="col-span-2 mt-1 flex flex-wrap items-center gap-3 rounded-lg bg-slate-50 px-3 py-2">
      <span className="text-sm text-slate-500">⚖ {t("terminal.live")}</span>
      <span
        data-testid={`live-${param.name}`}
        className={`text-xl font-bold tabular-nums ${stabil ? "text-slate-900" : "text-slate-400"}`}
      >
        {w?.wert != null ? `${formatZahl(String(w.wert), i18n.language)} ${w.einheit ?? ""}` : "–"}
      </span>
      <Badge tone={stabil ? "ok" : "warn"}>{status}</Badge>
      {uebernommen ? (
        <span className="ml-auto text-sm font-semibold text-emerald-700">
          ✓ {t("terminal.uebernommen")}
        </span>
      ) : (
        <Button
          className="ml-auto py-3"
          disabled={!aktiv || !stabil}
          onClick={(e) => {
            e.preventDefault();
            if (w?.wert != null) onUebernehmen(String(w.wert));
          }}
        >
          {t("terminal.uebernehmen")}
        </Button>
      )}
    </span>
  );
}

function ChargenKarte({
  ausfuehrung,
  aktiv,
  onBuchen,
}: {
  ausfuehrung: Ausfuehrung;
  aktiv: boolean;
  onBuchen: (position: ChargenPosition) => void;
}) {
  const { t, i18n } = useTranslation();
  const zahl = (w: string) => formatZahl(w, i18n.language);
  const { chargen } = ausfuehrung;
  return (
    <Card className="flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="font-semibold">{t("terminal.rohstoffe")}</h3>
        {chargen.erzeugnis && (
          <span className="ml-auto text-sm text-slate-600">
            {t("terminal.erzeugnisCharge")}{" "}
            <span className="font-mono font-semibold">{chargen.erzeugnis.chargennr}</span>
          </span>
        )}
      </div>
      <ul className="flex flex-col gap-2">
        {chargen.positionen
          .filter((p) => p.chargenpflichtig)
          .map((p) => {
            const gebucht = chargen.verbraeuche.filter((v) => v.material_id === p.material_id);
            const offen = Number(p.verbraucht) <= 0;
            return (
              <li
                key={p.material_id}
                aria-label={p.bezeichnung}
                className={`flex flex-wrap items-center gap-3 rounded-lg border-2 p-3 ${
                  offen ? "border-amber-300" : "border-emerald-200"
                }`}
              >
                <span className="min-w-48">
                  <span className="block font-semibold">{p.bezeichnung}</span>
                  <span className="font-mono text-xs text-slate-500">{p.nummer}</span>
                </span>
                <span className="tabular-nums">
                  {zahl(p.verbraucht)} / {zahl(p.soll)} {p.einheit}
                </span>
                <span className="flex flex-wrap gap-1">
                  {[...new Set(gebucht.map((v) => v.chargennr))].map((nr) => (
                    <Badge key={nr} tone="info">
                      {nr}
                    </Badge>
                  ))}
                </span>
                <Button
                  className="ml-auto py-3"
                  variant={offen ? "primary" : undefined}
                  disabled={!aktiv}
                  onClick={() => onBuchen(p)}
                >
                  {t("terminal.chargeScannenKurz")}
                </Button>
              </li>
            );
          })}
      </ul>
    </Card>
  );
}

/** Prüfstatus erlaubt eine Fertigungsprüfung (das Backend prüft dasselbe). */
const PRUEFBAR: readonly AuftragStatus[] = ["laufend", "unterbrochen", "beendet"];

function PruefKarte({ auftragId, status }: { auftragId: string; status: AuftragStatus }) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const darf = useCan("pruefung.erfassen");
  const [offen, setOffen] = useState(false);
  const key = ["terminal", "pruefungen", auftragId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => api.get<Pruefstand>(`/api/v1/auftraege/${auftragId}/pruefungen`),
    refetchInterval: AKTUALISIERUNG_MS,
  });
  const stand = query.data;
  if (!stand) return <ErrorBanner error={query.error} />;
  if (!stand.plan && stand.pruefungen.length === 0) return null;
  const plan = stand.plan;
  const faellig = stand.faellig > 0 && status !== "beendet";

  return (
    <Card
      className={`flex flex-col gap-3 p-4 ${faellig ? "border-2 border-amber-300 bg-amber-50" : ""}`}
    >
      {faellig && (
        <p className="text-lg font-semibold text-amber-900">
          🔍 {t("terminal.pruefungFaellig", { count: stand.faellig })}
        </p>
      )}
      <PruefstandAnzeige
        stand={stand}
        gross
        max={3}
        aktion={
          darf &&
          plan &&
          PRUEFBAR.includes(status) && (
            <Button
              variant={faellig ? "primary" : undefined}
              className="py-3 text-lg"
              onClick={() => setOffen(true)}
            >
              {t("qm.pruefungErfassen")}
            </Button>
          )
        }
      />
      {offen && plan && (
        <TerminalDialog titel={t("qm.pruefungErfassen")} onClose={() => setOffen(false)}>
          <PruefungFormular
            plan={plan}
            url={`/api/v1/auftraege/${auftragId}/pruefungen`}
            gross
            onErfasst={(neu) => {
              queryClient.setQueryData(key, neu);
              setOffen(false);
            }}
            onAbbrechen={() => setOffen(false)}
          />
        </TerminalDialog>
      )}
    </Card>
  );
}
