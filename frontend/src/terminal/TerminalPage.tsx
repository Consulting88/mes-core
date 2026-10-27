// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";

export function TerminalPage() {
  const { t } = useTranslation();
  return (
    <section>
      <h1 className="text-2xl font-semibold">{t("terminal.title")}</h1>
      <p className="mt-2 text-slate-600">{t("common.comingSoon")}</p>
    </section>
  );
}
