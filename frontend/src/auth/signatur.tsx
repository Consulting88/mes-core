// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useCallback, useMemo, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import {
  SignaturContext,
  type SignaturAnforderung,
  type SignaturDaten,
  type SignaturTokens,
  type Signieren,
} from "../api/client";
import { Button, inputClass } from "../components/ui";

interface Offen {
  anforderung: SignaturAnforderung;
  wiederholt: boolean;
  fertig: (daten: SignaturDaten | null) => void;
}

/** Stellt ``signieren`` für ``useApi`` bereit und zeigt den Signaturdialog. */
export function SignaturProvider({
  anmelden,
  children,
}: {
  anmelden: (anforderung: string) => Promise<SignaturTokens>;
  children: ReactNode;
}) {
  const [offen, setOffen] = useState<Offen | null>(null);
  const signieren = useCallback<Signieren>(
    (anforderung, wiederholt) =>
      new Promise((fertig) => setOffen({ anforderung, wiederholt, fertig })),
    [],
  );
  const schliessen = (daten: SignaturDaten | null) => {
    offen?.fertig(daten);
    // Ein abgebrochenes Popup kann sich spät melden: nur den eigenen Dialog schließen.
    setOffen((aktuell) => (aktuell === offen ? null : aktuell));
  };
  return (
    <SignaturContext.Provider value={signieren}>
      {children}
      {offen && (
        <SignaturDialog
          key={`${offen.anforderung.bedeutung}-${String(offen.wiederholt)}`}
          offen={offen}
          anmelden={anmelden}
          onFertig={schliessen}
        />
      )}
    </SignaturContext.Provider>
  );
}

function SignaturDialog({
  offen,
  anmelden,
  onFertig,
}: {
  offen: Offen;
  anmelden: (anforderung: string) => Promise<SignaturTokens>;
  onFertig: (daten: SignaturDaten | null) => void;
}) {
  const { t } = useTranslation();
  const [kommentar, setKommentar] = useState("");
  const [laeuft, setLaeuft] = useState(false);
  const [fehler, setFehler] = useState<string | null>(
    offen.wiederholt ? t("signatur.nichtAkzeptiert") : null,
  );
  const aktiv = useRef(true);
  const { bedeutung, hinweis, anforderung } = offen.anforderung;
  const titel = useMemo(() => t("signatur.titel", { bedeutung }), [t, bedeutung]);

  async function unterschreiben() {
    setLaeuft(true);
    setFehler(null);
    try {
      const tokens = await anmelden(anforderung);
      onFertig({ ...tokens, anforderung, bedeutung, kommentar: kommentar.trim() });
    } catch {
      if (aktiv.current) setFehler(t("signatur.anmeldungFehlgeschlagen"));
    } finally {
      if (aktiv.current) setLaeuft(false);
    }
  }

  return (
    <div className="fixed inset-0 z-30 flex items-start justify-center overflow-y-auto bg-slate-900/40 p-4">
      <div
        role="dialog"
        aria-label={titel}
        className="flex w-full max-w-lg flex-col gap-4 rounded-2xl bg-white p-6 shadow-2xl"
      >
        <h2 className="text-xl font-bold">{titel}</h2>
        <p>{hinweis}</p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-slate-500">{t("signatur.bedeutung")}</dt>
          <dd className="font-semibold">{bedeutung}</dd>
        </dl>
        <label className="flex flex-col gap-1 text-sm font-medium">
          {t("signatur.kommentar")}
          <textarea
            className={inputClass}
            rows={2}
            value={kommentar}
            onChange={(e) => setKommentar(e.target.value)}
          />
        </label>
        <p className="text-sm text-slate-600">{t("signatur.info")}</p>
        {fehler && (
          <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">
            {fehler}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button
            onClick={() => {
              aktiv.current = false;
              onFertig(null);
            }}
          >
            {t("common.abbrechen")}
          </Button>
          <Button variant="primary" disabled={laeuft} onClick={() => void unterschreiben()}>
            {t("signatur.unterschreiben")}
          </Button>
        </div>
      </div>
    </div>
  );
}
