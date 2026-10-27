// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import {
  InMemoryWebStorage,
  WebStorageStateStore,
  type User,
  type UserManagerSettings,
} from "oidc-client-ts";

import type { RuntimeConfig } from "../config";

export type OidcProviderSettings = UserManagerSettings & {
  onSigninCallback: (user: User | undefined) => void;
};

export interface SigninState {
  returnTo: string;
}

function isSigninState(value: unknown): value is SigninState {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as Record<string, unknown>).returnTo === "string"
  );
}

/** Nach dem Login zurück zur ursprünglich aufgerufenen Seite, ohne ?code=… in der URL. */
export function onSigninCallback(user: User | undefined): void {
  const target = isSigninState(user?.state) ? user.state.returnTo : "/";
  window.history.replaceState({}, document.title, target);
}

export function oidcSettings(config: RuntimeConfig): OidcProviderSettings {
  const origin = window.location.origin;
  return {
    authority: config.oidcAuthority,
    client_id: config.oidcClientId,
    redirect_uri: `${origin}/`,
    post_logout_redirect_uri: `${origin}/`,
    response_type: "code",
    scope: "openid profile",
    automaticSilentRenew: true,
    // Tokens nur im Arbeitsspeicher – nach Neuladen meldet die Keycloak-Sitzung still wieder an.
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
    onSigninCallback,
  };
}
