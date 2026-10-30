// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "react-oidc-context";

import { AccessTokenContext } from "./api/client";
import { App } from "./App";
import { useMe } from "./auth/me";
import { SignaturProvider } from "./auth/signatur";
import { popupAnmeldung } from "./auth/signaturAnmeldung";
import { FullPageMessage } from "./components/FullPageMessage";
import { useRuntimeConfig } from "./config";

export function AuthenticatedApp() {
  const auth = useAuth();
  const me = useMe();
  const { t } = useTranslation();
  const config = useRuntimeConfig();
  const anmelden = useMemo(
    () =>
      config ? popupAnmeldung(config) : () => Promise.reject(new Error("Keine Konfiguration")),
    [config],
  );

  if (me.isPending) return <FullPageMessage title={t("common.loading")} />;
  if (me.isError) {
    return <FullPageMessage title={t("common.loadError")} detail={me.error.message} />;
  }
  return (
    <AccessTokenContext.Provider value={auth.user?.access_token ?? null}>
      <SignaturProvider anmelden={anmelden}>
        <App me={me.data} onLogout={() => void auth.signoutRedirect()} />
      </SignaturProvider>
    </AccessTokenContext.Provider>
  );
}
