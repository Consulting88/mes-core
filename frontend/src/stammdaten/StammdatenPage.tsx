// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { AnlagenTab } from "./AnlagenTab";
import { MaterialienTab } from "./MaterialienTab";
import { PersonalTab } from "./PersonalTab";
import { RezepturenTab } from "./RezepturenTab";
import { StillstandsgruendeTab } from "./StillstandsgruendeTab";

const tabs = [
  { path: "materialien", labelKey: "stammdaten.tabs.materialien", element: <MaterialienTab /> },
  { path: "rezepturen", labelKey: "stammdaten.tabs.rezepturen", element: <RezepturenTab /> },
  { path: "anlagen", labelKey: "stammdaten.tabs.anlagen", element: <AnlagenTab /> },
  {
    path: "stillstandsgruende",
    labelKey: "stammdaten.tabs.stillstandsgruende",
    element: <StillstandsgruendeTab />,
  },
  { path: "personal", labelKey: "stammdaten.tabs.personal", element: <PersonalTab /> },
] as const;

export function StammdatenPage() {
  const { t } = useTranslation();
  return (
    <section className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{t("admin.title")}</h1>
      <nav aria-label={t("stammdaten.tabs.label")} className="flex gap-1 border-b border-slate-200">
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
        <Route index element={<Navigate to="materialien" replace />} />
        {tabs.map((tab) => (
          <Route key={tab.path} path={tab.path} element={tab.element} />
        ))}
      </Routes>
    </section>
  );
}
