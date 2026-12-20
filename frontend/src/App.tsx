// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { AuftraegePage } from "./auftraege/AuftraegePage";
import { ChargenPage } from "./chargen/ChargenPage";
import { MeContext, type Me, type Permission } from "./auth/me";
import { OfflineHinweis } from "./components/OfflineHinweis";
import { DashboardPage } from "./dashboard/DashboardPage";
import { ErpFehlerBadge, ErpRueckmeldungenPage } from "./erp/ErpRueckmeldungenPage";
import { PluginSeite } from "./plugins/PluginSeite";
import { SEITEN_PRAEFIX, seitenPfad, usePluginSeiten } from "./plugins/pluginSeiten";
import { InstandhaltungPage } from "./instandhaltung/InstandhaltungPage";
import { LeitstandPage } from "./leitstand/LeitstandPage";
import { PluginsPage } from "./plugins/PluginsPage";
import { QualitaetPage } from "./qualitaet/QualitaetPage";
import { StammdatenPage } from "./stammdaten/StammdatenPage";
import { TerminalPage } from "./terminal/TerminalPage";

interface Area {
  path: string;
  labelKey: string;
  /** Sichtbar, wenn mindestens eine dieser Berechtigungen vorliegt. */
  permissions: Permission[];
  element: ReactNode;
  /** Zusatz hinter dem Menüpunkt, z. B. Anzahl gescheiterter Rückmeldungen. */
  badge?: ReactNode;
}

const areas: Area[] = [
  {
    path: "/terminal",
    labelKey: "nav.terminal",
    permissions: ["auftrag.ausfuehren"],
    element: <TerminalPage />,
  },
  {
    path: "/auftraege",
    labelKey: "nav.auftraege",
    permissions: ["auftrag.planen", "auftrag.importieren"],
    element: <AuftraegePage />,
  },
  {
    path: "/leitstand",
    labelKey: "nav.leitstand",
    permissions: ["auftrag.planen"],
    element: <LeitstandPage />,
  },
  {
    path: "/chargen",
    labelKey: "nav.chargen",
    permissions: ["charge.status_setzen", "stammdaten.pflegen"],
    element: <ChargenPage />,
  },
  {
    path: "/qualitaet",
    labelKey: "nav.qualitaet",
    permissions: ["pruefplan.pflegen", "charge.status_setzen", "abweichung.bearbeiten"],
    element: <QualitaetPage />,
  },
  {
    path: "/instandhaltung",
    labelKey: "nav.instandhaltung",
    permissions: ["wartung.planen", "wartung.durchfuehren", "stoerung.bearbeiten"],
    element: <InstandhaltungPage />,
  },
  {
    path: "/stammdaten",
    labelKey: "nav.admin",
    // Auch die Qualität braucht den Bereich – zum Freigeben von Rezepturen.
    permissions: ["stammdaten.pflegen", "rezeptur.freigeben", "benutzer.verwalten"],
    element: <StammdatenPage />,
  },
  {
    path: "/erp",
    labelKey: "nav.erp",
    permissions: ["erp_rueckmeldung.senden", "auftrag.planen"],
    element: <ErpRueckmeldungenPage />,
    badge: <ErpFehlerBadge />,
  },
  {
    path: "/dashboard",
    labelKey: "nav.dashboard",
    permissions: ["lesen"],
    element: <DashboardPage />,
  },
  {
    path: "/plugins",
    labelKey: "nav.plugins",
    permissions: ["benutzer.verwalten"],
    element: <PluginsPage />,
  },
];

function Forbidden() {
  const { t } = useTranslation();
  return (
    <section>
      <h1 className="text-2xl font-semibold">{t("auth.forbidden.title")}</h1>
      <p className="mt-2 text-slate-600">{t("auth.forbidden.text")}</p>
    </section>
  );
}

export interface AppProps {
  me: Me;
  onLogout: () => void;
}

export function App({ me, onLogout }: AppProps) {
  const { t, i18n } = useTranslation();
  const plugins = usePluginSeiten();
  const sprache = i18n.language.slice(0, 2);
  const pluginSeiten = (plugins.data ?? []).flatMap((p) =>
    p.seiten.map((s) => ({
      pfad: seitenPfad(p.name, s.pfad),
      titel: s.titel[sprache] ?? s.titel.de ?? s.pfad,
    })),
  );
  const can = (area: Area) => area.permissions.some((p) => me.permissions.includes(p));
  const allowed = areas.filter(can);
  const home = allowed[0]?.path;

  return (
    <MeContext.Provider value={me}>
      <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
        <header className="flex flex-wrap items-center gap-6 bg-slate-900 px-6 py-3 text-white">
          <span className="text-lg font-bold">{t("app.name")}</span>
          <nav aria-label={t("nav.label")} className="flex gap-2">
            {allowed.map(({ path, labelKey, badge }) => (
              <NavLink
                key={path}
                to={path}
                className={({ isActive }) =>
                  `rounded-sm px-3 py-2 text-base ${isActive ? "bg-slate-700" : "hover:bg-slate-800"}`
                }
              >
                {t(labelKey)}
                {badge}
              </NavLink>
            ))}
            {pluginSeiten.map(({ pfad, titel }) => (
              <NavLink
                key={pfad}
                to={pfad}
                className={({ isActive }) =>
                  `rounded-sm px-3 py-2 text-base ${isActive ? "bg-slate-700" : "hover:bg-slate-800"}`
                }
              >
                {titel}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-4">
            <span className="text-right text-sm leading-tight">
              <span className="block font-semibold">{me.name}</span>
              <span className="block text-slate-300">
                {me.roles.map((role) => t(`roles.${role}`)).join(", ")}
              </span>
            </span>
            <button
              type="button"
              onClick={onLogout}
              className="rounded-sm border border-slate-500 px-3 py-2 text-base hover:bg-slate-800"
            >
              {t("auth.logout")}
            </button>
          </div>
        </header>
        <OfflineHinweis />
        <main className="flex-1 p-6">
          <Routes>
            <Route path="/" element={home ? <Navigate to={home} replace /> : <Forbidden />} />
            {areas.map((area) => (
              <Route
                key={area.path}
                path={`${area.path}/*`}
                element={can(area) ? area.element : <Forbidden />}
              />
            ))}
            <Route path={`${SEITEN_PRAEFIX}/:plugin/:seite`} element={<PluginSeite />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </MeContext.Provider>
  );
}
