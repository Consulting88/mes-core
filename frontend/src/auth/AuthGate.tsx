// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useEffect, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useAuth } from "react-oidc-context";

import { FullPageMessage } from "../components/FullPageMessage";
import type { SigninState } from "./oidc";

/** Rendert die Kinder nur mit gültiger Anmeldung; sonst Weiterleitung zu Keycloak. */
export function AuthGate({ children }: { children: ReactNode }) {
  const auth = useAuth();
  const { t } = useTranslation();
  const mustSignIn =
    !auth.isLoading && !auth.isAuthenticated && !auth.activeNavigator && !auth.error;

  useEffect(() => {
    if (!mustSignIn) return;
    const state: SigninState = {
      returnTo: window.location.pathname + window.location.search,
    };
    void auth.signinRedirect({ state });
  }, [mustSignIn, auth]);

  if (auth.error) {
    return <FullPageMessage title={t("auth.error")} detail={auth.error.message} />;
  }
  if (!auth.isAuthenticated) {
    return <FullPageMessage title={t("auth.redirecting")} />;
  }
  return children;
}
