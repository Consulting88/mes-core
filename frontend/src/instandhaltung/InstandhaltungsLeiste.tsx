// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "../api/client";
import type { Equipment, Page, Stoermeldung, Wartungsplan } from "../api/types";
import { useCan } from "../auth/me";
import { Button } from "../components/ui";
import { TerminalDialog } from "../terminal/Dialoge";
import { STOERMELDUNGEN_URL, WARTUNGSPLAENE_URL } from "./format";
import { StoerungMelden } from "./StoerungMelden";

const AKTUALISIERUNG_MS = 60_000;

/** Am Werkerterminal: fällige Wartungen und offene Störungen der Linie, „Störung melden“. */
export function InstandhaltungsLeiste({
  linie,
  maschinen,
}: {
  linie: Equipment;
  maschinen: Equipment[];
}) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const darfMelden = useCan("stoerung.melden");
  const [dialog, setDialog] = useState(false);
  const [gemeldet, setGemeldet] = useState<string | null>(null);
  const wartungen = useQuery({
    queryKey: ["wartungsplaene", "terminal", linie.id],
    queryFn: () =>
      api.get<Wartungsplan[]>(WARTUNGSPLAENE_URL, { equipment_id: linie.id, faellig: true }),
    refetchInterval: AKTUALISIERUNG_MS,
  });
  const stoerungen = useQuery({
    queryKey: ["stoermeldungen", "terminal", linie.id],
    queryFn: () =>
      api.get<Page<Stoermeldung>>(STOERMELDUNGEN_URL, {
        equipment_id: linie.id,
        offen: true,
        limit: 1,
      }),
    refetchInterval: AKTUALISIERUNG_MS,
  });
  // Bald fällig ist Sache der Instandhaltung; am Terminal nur, was jetzt dran ist.
  const dran = (wartungen.data ?? []).filter(
    (w) => w.faelligkeit === "faellig" || w.faelligkeit === "ueberfaellig",
  );
  const offen = stoerungen.data?.total ?? 0;

  return (
    <div className="flex flex-wrap items-center gap-2">
      {dran.map((w) => (
        <span
          key={w.id}
          className={`rounded-lg px-3 py-2 text-sm font-medium ${
            w.faelligkeit === "ueberfaellig"
              ? "bg-red-100 text-red-900"
              : "bg-amber-100 text-amber-900"
          }`}
        >
          🔧{" "}
          {t("ih.terminal.wartung", {
            status: t(`ih.faelligkeit.${w.faelligkeit}`),
            bezeichnung: w.bezeichnung,
            equipment: w.equipment,
          })}
        </span>
      ))}
      {offen > 0 && (
        <span className="rounded-lg bg-red-100 px-3 py-2 text-sm font-medium text-red-900">
          ⚠ {t("ih.terminal.stoerungenOffen", { count: offen })}
        </span>
      )}
      {gemeldet && (
        <span role="status" className="text-sm font-medium text-emerald-800">
          {t("ih.stoerung.gemeldet", { nummer: gemeldet })}
        </span>
      )}
      {darfMelden && (
        <Button
          variant="danger"
          className="ml-auto py-3 text-lg"
          onClick={() => {
            setGemeldet(null);
            setDialog(true);
          }}
        >
          ⚠ {t("ih.stoerung.melden")}
        </Button>
      )}
      {dialog && (
        <TerminalDialog titel={t("ih.stoerung.melden")} onClose={() => setDialog(false)}>
          <StoerungMelden
            orte={[linie, ...maschinen]}
            vorauswahl={linie.id}
            gross
            onGemeldet={(m) => {
              setGemeldet(m.nummer);
              setDialog(false);
              void queryClient.invalidateQueries({ queryKey: ["stoermeldungen"] });
            }}
            onAbbrechen={() => setDialog(false)}
          />
        </TerminalDialog>
      )}
    </div>
  );
}
