// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { User } from "oidc-client-ts";
import { afterEach, describe, expect, it } from "vitest";

import { oidcSettings, onSigninCallback } from "./oidc";

afterEach(() => {
  window.history.replaceState({}, "", "/");
});

describe("onSigninCallback", () => {
  it("kehrt zur ursprünglichen Seite zurück und entfernt ?code", () => {
    window.history.replaceState({}, "", "/?code=abc&state=xyz");

    onSigninCallback({ state: { returnTo: "/admin" } } as unknown as User);

    expect(window.location.pathname + window.location.search).toBe("/admin");
  });

  it("fällt ohne gültigen State auf / zurück", () => {
    window.history.replaceState({}, "", "/?code=abc");

    onSigninCallback(undefined);

    expect(window.location.pathname + window.location.search).toBe("/");
  });
});

describe("oidcSettings", () => {
  it("nutzt Authorization Code (PKCE) und Redirect auf den eigenen Origin", () => {
    const settings = oidcSettings({
      oidcAuthority: "http://kc.test/realms/mes",
      oidcClientId: "mes-frontend",
    });

    expect(settings.response_type).toBe("code");
    expect(settings.redirect_uri).toBe(`${window.location.origin}/`);
    expect(settings.client_id).toBe("mes-frontend");
  });
});
