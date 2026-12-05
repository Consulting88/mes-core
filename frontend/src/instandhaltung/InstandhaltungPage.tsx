// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { StoerungenTab } from "./StoerungenTab";
import { WartungTab } from "./WartungTab";

const tabs = [
  { path: "wartung", labelKey: "ih.tabs.wartung", element: <WartungTab /> },
  { path: "stoerungen", labelKey: "ih.tabs.stoerungen", element: <StoerungenTab /> },
] as const;

export function InstandhaltungPage() {
  const { t } = useTranslation();
  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("ih.title")}</h1>
      <nav aria-label={t("ih.tabs.label")} className="flex gap-1 border-b border-slate-200">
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
