// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Auftrag, Equipment } from "../api/types";
import { formatTermin, STATUS_TONE } from "../auftraege/format";
import { Badge, Button, Card, Empty, ErrorBanner } from "../components/ui";
import { InstandhaltungsLeiste } from "../instandhaltung/InstandhaltungsLeiste";
import { AuftragAnsicht } from "./AuftragAnsicht";

/** Alle Terminal-Abfragen aktualisieren sich in diesem Takt (Live per MQTT folgt in Schritt 7). */
export const AKTUALISIERUNG_MS = 10_000;
const LINIE_KEY = "mes.terminal.linie";

function gespeicherteLinie(): string | null {
  try {
    return window.localStorage.getItem(LINIE_KEY);
  } catch {
    return null;
  }
}

function speichereLinie(id: string | null) {
  try {
    if (id) window.localStorage.setItem(LINIE_KEY, id);
    else window.localStorage.removeItem(LINIE_KEY);
  } catch {
    // Ohne Speicher fragt das Terminal beim nächsten Laden erneut nach der Linie.
  }
}

export function TerminalPage() {
  const { t } = useTranslation();
  const api = useApi();
  const [linieId, setLinieId] = useState<string | null>(gespeicherteLinie);
  const linien = useQuery({
    queryKey: ["equipment"],
    queryFn: () => api.get<Equipment[]>("/api/v1/equipment", { aktiv: true }),
    select: (alle) => alle.filter((e) => e.typ === "linie" || e.typ === "maschine"),
  });
  const linie = linien.data?.find((l) => l.id === linieId);
  const maschinen = linien.data?.filter((e) => e.parent_id === linieId) ?? [];

  // Gespeicherte Linie existiert nicht mehr (gelöscht/deaktiviert) → erneut wählen. Ohne
  // `linie` zeigt die Seite ohnehin die Auswahl; hier wird nur der Speicher bereinigt.
  const verwaist = Boolean(linien.data && linieId && !linie);
  useEffect(() => {
    if (verwaist) speichereLinie(null);
  }, [verwaist]);

  const waehle = (id: string | null) => {
    speichereLinie(id);
    setLinieId(id);
  };

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-4">
        <h1 className="text-2xl font-semibold">{t("terminal.title")}</h1>
        {linie && (
          <>
            <span className="rounded-lg bg-slate-900 px-4 py-2 text-lg font-semibold text-white">
              {linie.bezeichnung}
            </span>
            <Button className="ml-auto" onClick={() => waehle(null)}>
              {t("terminal.linieWechseln")}
            </Button>
          </>
        )}
      </div>
      <ErrorBanner error={linien.error} />
      {linie ? (
        <>
          <InstandhaltungsLeiste linie={linie} maschinen={maschinen} />
          <LinienTerminal linie={linie} />
        </>
      ) : (
        <LinienAuswahl linien={linien.data} onWahl={waehle} />
      )}
    </section>
  );
}

function LinienAuswahl({
  linien,
  onWahl,
}: {
  linien: Equipment[] | undefined;
  onWahl: (id: string) => void;
}) {
  const { t } = useTranslation();
  if (!linien) return null;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-lg text-slate-600">{t("terminal.linieWaehlen")}</p>
      {linien.length === 0 && <Empty>{t("terminal.keineLinien")}</Empty>}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {linien.map((l) => (
          <button
            key={l.id}
            type="button"
            onClick={() => onWahl(l.id)}
            className="flex flex-col items-start gap-1 rounded-xl border-2 border-slate-200 bg-white p-5 text-left hover:border-blue-500"
          >
            <span className="text-xl font-semibold">{l.bezeichnung}</span>
            <span className="font-mono text-sm text-slate-500">{l.uns_pfad}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function LinienTerminal({ linie }: { linie: Equipment }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [gewaehlt, setGewaehlt] = useState<string | null>(null);
  const auftraege = useQuery({
    queryKey: ["terminal", linie.id, "auftraege"],
    queryFn: () => api.get<Auftrag[]>(`/api/v1/terminal/linien/${linie.id}/auftraege`),
    refetchInterval: AKTUALISIERUNG_MS,
  });

  const aktiv = auftraege.data?.find((a) => a.status === "laufend" || a.status === "unterbrochen");
  const offen = gewaehlt ?? aktiv?.id ?? null;

  if (offen) {
    return (
      <AuftragAnsicht
        auftragId={offen}
        linie={linie}
        onZurueck={aktiv && aktiv.id === offen ? undefined : () => setGewaehlt(null)}
        onFertig={() => setGewaehlt(null)}
      />
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <ErrorBanner error={auftraege.error} />
      <h2 className="text-lg font-semibold">{t("terminal.anstehend")}</h2>
      {auftraege.data?.length === 0 && (
        <Card>
          <Empty>{t("terminal.keineAuftraege")}</Empty>
        </Card>
      )}
      {auftraege.data?.map((a) => (
        <button
          key={a.id}
          type="button"
          onClick={() => setGewaehlt(a.id)}
          className="flex flex-wrap items-center gap-4 rounded-xl border-2 border-slate-200 bg-white p-5 text-left hover:border-blue-500"
        >
          <span className="font-mono text-lg font-semibold">{a.erp_nr}</span>
          <span className="text-lg">{a.material_bezeichnung}</span>
          <span className="text-slate-500">
            {new Intl.NumberFormat(i18n.language).format(Number(a.sollmenge))} {a.einheit}
          </span>
          <span className="text-slate-500">{formatTermin(a.termin, i18n.language)}</span>
          <span className="ml-auto">
            <Badge tone={STATUS_TONE[a.status]}>{t(`auftraege.status.${a.status}`)}</Badge>
          </span>
        </button>
      ))}
    </div>
  );
}
