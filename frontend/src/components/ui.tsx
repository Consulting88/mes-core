// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Kleine UI-Bausteine im Stil der Design-Vorschau (docs/design-preview).

import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";

type Variant = "primary" | "ghost" | "ok" | "warn" | "danger";

const variants: Record<Variant, string> = {
  primary: "bg-blue-600 text-white hover:bg-blue-700 disabled:bg-blue-300",
  ghost: "border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-50",
  ok: "bg-emerald-600 text-white hover:bg-emerald-700 disabled:bg-emerald-300",
  warn: "border border-amber-300 bg-amber-100 text-amber-900 hover:bg-amber-200",
  danger: "border border-red-300 bg-white text-red-700 hover:bg-red-50",
};

export function Button({
  variant = "ghost",
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition ${variants[variant]} ${className}`}
      {...props}
    />
  );
}

type Tone = "ok" | "warn" | "bad" | "info" | "gray";

const tones: Record<Tone, string> = {
  ok: "bg-emerald-100 text-emerald-800",
  warn: "bg-amber-100 text-amber-800",
  bad: "bg-red-100 text-red-800",
  info: "bg-blue-100 text-blue-800",
  gray: "bg-slate-200 text-slate-700",
};

export function Badge({ tone = "gray", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${tones[tone]}`}
    >
      {children}
    </span>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <div className={`rounded-xl border border-slate-200 bg-white shadow-xs ${className}`}>
      {children}
    </div>
  );
}

export function Field({
  label,
  error,
  children,
  hint,
}: {
  label: string;
  error?: string;
  hint?: string;
  children: ReactNode;
}) {
  // Hinweis und Fehler außerhalb des <label>, damit der zugängliche Name nur das Label ist.
  return (
    <div className="flex flex-col gap-1 text-sm">
      <label className="flex flex-col gap-1">
        <span className="font-medium text-slate-700">{label}</span>
        {children}
      </label>
      {hint && !error && <span className="text-xs text-slate-500">{hint}</span>}
      {error && (
        <span role="alert" className="text-xs font-medium text-red-700">
          {error}
        </span>
      )}
    </div>
  );
}

export const inputClass =
  "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-hidden focus:ring-2 focus:ring-blue-100 disabled:bg-slate-100";

/** Seitliches Panel für Anlegen/Bearbeiten. */
export function SidePanel({
  title,
  onClose,
  children,
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div className="fixed inset-0 z-20 flex justify-end bg-slate-900/30">
      <aside
        role="dialog"
        aria-label={title}
        className="flex h-full w-full max-w-md flex-col gap-4 overflow-y-auto bg-white p-6 shadow-2xl"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-bold">{title}</h2>
          <Button onClick={onClose} aria-label={t("common.close")}>
            ✕
          </Button>
        </div>
        {children}
      </aside>
    </div>
  );
}

/** Fehlermeldung zu einem API-Fehler; bei 412 mit „Neu laden“. */
export function ErrorBanner({ error, onReload }: { error: unknown; onReload?: () => unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  const isConflict = error instanceof ApiError && error.status === 412;
  const message = error instanceof Error ? error.message : t("errors.generic");
  return (
    <div
      role="alert"
      className="flex items-start justify-between gap-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"
    >
      <div>
        <p className="font-semibold">
          {isConflict
            ? t("errors.conflictTitle")
            : error instanceof ApiError
              ? error.title
              : t("errors.generic")}
        </p>
        <p>{message}</p>
        {error instanceof ApiError && error.errors.length > 0 && (
          <ul className="mt-1 list-disc pl-5">
            {error.errors.map((e) => (
              <li key={`${e.feld}-${e.meldung}`}>{e.meldung}</li>
            ))}
          </ul>
        )}
      </div>
      {isConflict && onReload && (
        <Button variant="danger" onClick={() => void onReload()}>
          {t("errors.reload")}
        </Button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="p-6 text-center text-sm text-slate-500">{children}</p>;
}
