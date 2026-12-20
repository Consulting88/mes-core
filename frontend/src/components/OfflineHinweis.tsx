// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

function abonnieren(melden: () => void): () => void {
  window.addEventListener("online", melden);
  window.addEventListener("offline", melden);
  return () => {
    window.removeEventListener("online", melden);
    window.removeEventListener("offline", melden);
  };
}

/** Leiste über der Seite, solange das Gerät kein Netz hat. */
export function OfflineHinweis() {
  const { t } = useTranslation();
  const online = useSyncExternalStore(abonnieren, () => navigator.onLine);
  if (online) return null;
  return (
    <p role="status" className="bg-amber-400 px-6 py-3 text-lg font-semibold text-slate-900">
      ⚠ {t("common.offline")}
    </p>
  );
}
