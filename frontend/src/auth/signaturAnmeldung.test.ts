// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { UserManager, type User } from "oidc-client-ts";
import { afterEach, describe, expect, it, vi } from "vitest";

import { popupAnmeldung } from "./signaturAnmeldung";

const CONFIG = { oidcAuthority: "http://idp.test/realms/mes", oidcClientId: "mes-frontend" };

function popupLiefert(user: Partial<User>) {
  return vi.spyOn(UserManager.prototype, "signinPopup").mockResolvedValue(user as User);
}

describe("Anmeldung zur Signatur", () => {
  afterEach(() => vi.restoreAllMocks());

  it("verlangt das Passwort und bindet die Anmeldung an die Anforderung", async () => {
    const popup = popupLiefert({ access_token: "access", id_token: "id" });

    const tokens = await popupAnmeldung(CONFIG)("anf-1");

    expect(tokens).toEqual({ token: "access", nachweis: "id" });
    expect(popup).toHaveBeenCalledWith(
      expect.objectContaining({ prompt: "login", max_age: 0, nonce: "anf-1" }),
    );
  });

  it("scheitert ohne ID-Token", async () => {
    popupLiefert({ access_token: "access" });
    await expect(popupAnmeldung(CONFIG)("anf-1")).rejects.toThrow("ID-Token");
  });
});
