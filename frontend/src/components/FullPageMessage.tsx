// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

export function FullPageMessage({ title, detail }: { title: string; detail?: string }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-2 bg-slate-50 p-6">
      <p className="text-xl font-semibold text-slate-900">{title}</p>
      {detail && <p className="text-slate-600">{detail}</p>}
    </div>
  );
}
