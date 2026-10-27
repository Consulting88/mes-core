// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { AdminPage } from "./admin/AdminPage";
import { DashboardPage } from "./dashboard/DashboardPage";
import { TerminalPage } from "./terminal/TerminalPage";

const navItems = [
  { to: "/terminal", key: "nav.terminal" },
  { to: "/admin", key: "nav.admin" },
  { to: "/dashboard", key: "nav.dashboard" },
] as const;

export function App() {
  const { t } = useTranslation();

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <header className="flex items-center gap-6 bg-slate-900 px-6 py-3 text-white">
        <span className="text-lg font-bold">{t("app.name")}</span>
        <nav aria-label={t("nav.label")} className="flex gap-2">
          {navItems.map(({ to, key }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `rounded px-3 py-2 text-base ${isActive ? "bg-slate-700" : "hover:bg-slate-800"}`
              }
            >
              {t(key)}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="flex-1 p-6">
        <Routes>
          <Route path="/" element={<Navigate to="/terminal" replace />} />
          <Route path="/terminal" element={<TerminalPage />} />
          <Route path="/admin" element={<AdminPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
        </Routes>
      </main>
    </div>
  );
}
