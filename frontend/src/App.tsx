// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { AdminPage } from "./admin/AdminPage";
import type { Me, Permission } from "./auth/me";
import { DashboardPage } from "./dashboard/DashboardPage";
import { TerminalPage } from "./terminal/TerminalPage";

interface Area {
  path: string;
  labelKey: string;
  permission: Permission;
  element: ReactNode;
}

const areas: Area[] = [
  {
    path: "/terminal",
    labelKey: "nav.terminal",
    permission: "auftrag.ausfuehren",
    element: <TerminalPage />,
  },
  {
    path: "/admin",
    labelKey: "nav.admin",
    permission: "stammdaten.pflegen",
    element: <AdminPage />,
  },
  {
    path: "/dashboard",
    labelKey: "nav.dashboard",
    permission: "lesen",
    element: <DashboardPage />,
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
  const { t } = useTranslation();
  const allowed = areas.filter((area) => me.permissions.includes(area.permission));
  const home = allowed[0]?.path;

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <header className="flex flex-wrap items-center gap-6 bg-slate-900 px-6 py-3 text-white">
        <span className="text-lg font-bold">{t("app.name")}</span>
        <nav aria-label={t("nav.label")} className="flex gap-2">
          {allowed.map(({ path, labelKey }) => (
            <NavLink
              key={path}
              to={path}
              className={({ isActive }) =>
                `rounded px-3 py-2 text-base ${isActive ? "bg-slate-700" : "hover:bg-slate-800"}`
              }
            >
              {t(labelKey)}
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
            className="rounded border border-slate-500 px-3 py-2 text-base hover:bg-slate-800"
          >
            {t("auth.logout")}
          </button>
        </div>
      </header>
      <main className="flex-1 p-6">
        <Routes>
          <Route path="/" element={home ? <Navigate to={home} replace /> : <Forbidden />} />
          {areas.map((area) => (
            <Route
              key={area.path}
              path={area.path}
              element={me.permissions.includes(area.permission) ? area.element : <Forbidden />}
            />
          ))}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
