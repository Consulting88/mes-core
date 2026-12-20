// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { InMemoryWebStorage, UserManager, WebStorageStateStore } from "oidc-client-ts";

import type { SignaturTokens } from "../api/client";
import type { RuntimeConfig } from "../config";

export const CALLBACK_PFAD = "/signatur-callback";

/** Eigener UserManager im Speicher: die Anmeldung zur Signatur ersetzt nicht die Sitzung. */
function signaturManager(config: RuntimeConfig): UserManager {
  return new UserManager({
    authority: config.oidcAuthority,
    client_id: config.oidcClientId,
    redirect_uri: `${window.location.origin}${CALLBACK_PFAD}`,
    popup_redirect_uri: `${window.location.origin}${CALLBACK_PFAD}`,
    response_type: "code",
    scope: "openid profile",
    automaticSilentRenew: false,
    monitorSession: false,
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
  });
}

/**
 * Erneute Anmeldung im Popup (Keycloak fragt das Passwort ab) für genau eine Anforderung:
 * Ihre ID steht danach als ``nonce`` im ID-Token, der Server lässt sie nur einmal gelten.
 */
export function popupAnmeldung(
  config: RuntimeConfig,
): (anforderung: string) => Promise<SignaturTokens> {
  return async (anforderung) => {
    const user = await signaturManager(config).signinPopup({
      prompt: "login",
      max_age: 0,
      nonce: anforderung,
      popupAbortOnClose: true, // sonst wartet der Dialog ewig auf ein geschlossenes Fenster
    });
    if (!user.id_token) throw new Error("Anmeldung ohne ID-Token");
    return { token: user.access_token, nachweis: user.id_token };
  };
}

/** Im Popup nach der Anmeldung: Ergebnis an das Hauptfenster melden. */
export async function signaturCallback(config: RuntimeConfig): Promise<void> {
  await signaturManager(config).signinPopupCallback();
}
