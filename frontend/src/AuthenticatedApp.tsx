// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useTranslation } from "react-i18next";
import { useAuth } from "react-oidc-context";

import { AccessTokenContext } from "./api/client";
import { App } from "./App";
import { useMe } from "./auth/me";
import { FullPageMessage } from "./components/FullPageMessage";

export function AuthenticatedApp() {
  const auth = useAuth();
  const me = useMe();
  const { t } = useTranslation();

  if (me.isPending) return <FullPageMessage title={t("common.loading")} />;
  if (me.isError) {
    return <FullPageMessage title={t("common.loadError")} detail={me.error.message} />;
  }
  return (
    <AccessTokenContext.Provider value={auth.user?.access_token ?? null}>
      <App me={me.data} onLogout={() => void auth.signoutRedirect()} />
    </AccessTokenContext.Provider>
  );
}
