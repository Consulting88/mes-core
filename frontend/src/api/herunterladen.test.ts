// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";

import { server } from "../test/server";
import { ApiError, herunterladen } from "./client";

describe("herunterladen", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lädt mit Token und bietet die Datei unter dem Namen an", async () => {
    let auth: string | null = null;
    let suche: string | null = null;
    server.use(
      http.get("*/api/v1/plugins/x/export.csv", ({ request }) => {
        auth = request.headers.get("Authorization");
        suche = new URL(request.url).searchParams.get("tabelle");
        return new HttpResponse("a;b\r\n", { headers: { "Content-Type": "text/csv" } });
      }),
    );
    const erzeugen = vi.fn(() => "blob:datei");
    const freigeben = vi.fn();
    Object.assign(URL, { createObjectURL: erzeugen, revokeObjectURL: freigeben });
    const klick = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    await herunterladen("/api/v1/plugins/x/export.csv", "tok", "export.csv", {
      tabelle: "material",
      leer: "",
    });

    expect(auth).toBe("Bearer tok");
    expect(suche).toBe("material");
    expect(erzeugen).toHaveBeenCalledOnce();
    expect(klick).toHaveBeenCalledOnce();
    expect((klick.mock.contexts[0] as HTMLAnchorElement).download).toBe("export.csv");
    expect(freigeben).toHaveBeenCalledWith("blob:datei");
  });

  it("meldet Fehler der API als ApiError", async () => {
    server.use(
      http.get("*/api/v1/x.csv", () =>
        HttpResponse.json({ title: "Keine Berechtigung", status: 403 }, { status: 403 }),
      ),
    );
    await expect(herunterladen("/api/v1/x.csv", "tok", "x.csv")).rejects.toBeInstanceOf(ApiError);
  });
});
