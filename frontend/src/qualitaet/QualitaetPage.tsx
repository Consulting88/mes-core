// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { AbweichungenTab } from "./AbweichungenTab";
import { PruefplaeneTab } from "./PruefplaeneTab";
import { PruefungenTab } from "./PruefungenTab";
import { RegelkarteTab } from "./RegelkarteTab";

const tabs = [
  { path: "pruefplaene", labelKey: "qm.tabs.pruefplaene", element: <PruefplaeneTab /> },
  { path: "pruefungen", labelKey: "qm.tabs.pruefungen", element: <PruefungenTab /> },
  { path: "regelkarte", labelKey: "qm.tabs.regelkarte", element: <RegelkarteTab /> },
  { path: "abweichungen", labelKey: "qm.tabs.abweichungen", element: <AbweichungenTab /> },
] as const;

export function QualitaetPage() {
  const { t } = useTranslation();
  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("qm.title")}</h1>
      <nav aria-label={t("qm.tabs.label")} className="flex gap-1 border-b border-slate-200">
        {tabs.map((tab) => (
          <NavLink
            key={tab.path}
            to={tab.path}
            className={({ isActive }) =>
              `-mb-px border-b-[3px] px-4 py-2 text-sm font-semibold ${
                isActive
                  ? "border-blue-600 text-blue-700"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`
            }
          >
            {t(tab.labelKey)}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route index element={<Navigate to={tabs[0].path} replace />} />
        {tabs.map((tab) => (
          <Route key={tab.path} path={tab.path} element={tab.element} />
        ))}
      </Routes>
    </section>
  );
}
