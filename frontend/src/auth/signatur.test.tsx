// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { AccessTokenContext, useApi, type SignaturTokens } from "../api/client";
import { server } from "../test/server";
import { SignaturProvider } from "./signatur";

function Anlegen() {
  const api = useApi();
  const [ergebnis, setErgebnis] = useState("");
  return (
    <>
      <button
        onClick={() =>
          void api
            .post<{ nummer: string }>("/api/v1/materialien", { nummer: "M-1" })
            .then((m) => setErgebnis(`angelegt ${m.nummer}`))
            .catch((e: unknown) =>
              setErgebnis(`Fehler: ${e instanceof Error ? e.message : String(e)}`),
            )
        }
      >
        Anlegen
      </button>
      <output>{ergebnis}</output>
    </>
  );
}

function renderMit(anmelden: (anforderung: string) => Promise<SignaturTokens>) {
  render(
    <AccessTokenContext.Provider value="sitzung">
      <SignaturProvider anmelden={anmelden}>
        <Anlegen />
      </SignaturProvider>
    </AccessTokenContext.Provider>,
  );
}

const TOKENS: SignaturTokens = { token: "frisches-token", nachweis: "id-token" };

const GEFORDERT = {
  title: "Signatur erforderlich",
  status: 428,
  detail: "Neue Materialien werden unterschrieben.",
  signatur: {
    bedeutung: "Anlage",
    hinweis: "Neue Materialien werden unterschrieben.",
    anforderung: "anf-1",
  },
};

describe("Signaturpflicht", () => {
  it("fragt die Signatur ab und wiederholt die Anfrage mit den Signatur-Headern", async () => {
    const anfragen: Headers[] = [];
    server.use(
      http.post("*/api/v1/materialien", ({ request }) => {
        anfragen.push(request.headers);
        if (!request.headers.get("X-MES-Signatur")) {
          return HttpResponse.json(GEFORDERT, { status: 428 });
        }
        return HttpResponse.json({ nummer: "M-1" }, { status: 201 });
      }),
    );
    const anmelden = vi.fn().mockResolvedValue(TOKENS);
    renderMit(anmelden);

    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    const dialog = await screen.findByRole("dialog", { name: /Anlage/ });
    expect(dialog).toHaveTextContent("Neue Materialien werden unterschrieben.");
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Geprüft – ok" } });
    fireEvent.click(screen.getByRole("button", { name: /unterschreiben/ }));

    expect(await screen.findByText("angelegt M-1")).toBeInTheDocument();
    expect(anmelden.mock.calls).toEqual([["anf-1"]]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const zweite = anfragen[1];
    expect(zweite?.get("Authorization")).toBe("Bearer sitzung");
    expect(zweite?.get("X-MES-Signatur")).toBe("frisches-token");
    expect(zweite?.get("X-MES-Signatur-Nachweis")).toBe("id-token");
    expect(zweite?.get("X-MES-Signatur-Anforderung")).toBe("anf-1");
    expect(decodeURIComponent(zweite?.get("X-MES-Signatur-Bedeutung") ?? "")).toBe("Anlage");
    expect(decodeURIComponent(zweite?.get("X-MES-Signatur-Kommentar") ?? "")).toBe("Geprüft – ok");
  });

  it("bleibt beim Fehler, wenn der Benutzer abbricht", async () => {
    server.use(
      http.post("*/api/v1/materialien", () => HttpResponse.json(GEFORDERT, { status: 428 })),
    );
    renderMit(vi.fn());

    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await screen.findByRole("dialog");
    fireEvent.click(screen.getByRole("button", { name: "Abbrechen" }));

    expect(
      await screen.findByText("Fehler: Neue Materialien werden unterschrieben."),
    ).toBeInTheDocument();
  });

  it("zeigt einen Fehler, wenn die Anmeldung scheitert, und lässt es erneut versuchen", async () => {
    server.use(
      http.post("*/api/v1/materialien", ({ request }) =>
        request.headers.get("X-MES-Signatur")
          ? HttpResponse.json({ nummer: "M-1" }, { status: 201 })
          : HttpResponse.json(GEFORDERT, { status: 428 }),
      ),
    );
    const anmelden = vi
      .fn()
      .mockRejectedValueOnce(new Error("Popup closed"))
      .mockResolvedValueOnce(TOKENS);
    renderMit(anmelden);

    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await screen.findByRole("dialog");
    fireEvent.click(screen.getByRole("button", { name: /unterschreiben/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("abgebrochen");

    fireEvent.click(screen.getByRole("button", { name: /unterschreiben/ }));
    await waitFor(() => expect(screen.getByText("angelegt M-1")).toBeInTheDocument());
  });

  it("meldet für eine neue Anforderung neu an, wenn die erste nicht mehr gilt", async () => {
    server.use(
      http.post("*/api/v1/materialien", ({ request }) => {
        const anforderung = request.headers.get("X-MES-Signatur-Anforderung");
        if (anforderung === "anf-2") return HttpResponse.json({ nummer: "M-1" }, { status: 201 });
        const signatur = { ...GEFORDERT.signatur, anforderung: anforderung ? "anf-2" : "anf-1" };
        return HttpResponse.json({ ...GEFORDERT, signatur }, { status: 428 });
      }),
    );
    const anmelden = vi.fn().mockResolvedValue(TOKENS);
    renderMit(anmelden);

    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await screen.findByRole("dialog");
    fireEvent.click(screen.getByRole("button", { name: /unterschreiben/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("nicht akzeptiert");
    fireEvent.click(screen.getByRole("button", { name: /unterschreiben/ }));

    expect(await screen.findByText("angelegt M-1")).toBeInTheDocument();
    expect(anmelden.mock.calls).toEqual([["anf-1"], ["anf-2"]]);
  });

  it("wiederholt mit dem inzwischen erneuerten Sitzungstoken", async () => {
    const sitzungen: (string | null)[] = [];
    server.use(
      http.post("*/api/v1/materialien", ({ request }) => {
        sitzungen.push(request.headers.get("Authorization"));
        return request.headers.get("X-MES-Signatur")
          ? HttpResponse.json({ nummer: "M-1" }, { status: 201 })
          : HttpResponse.json(GEFORDERT, { status: 428 });
      }),
    );
    const anmelden = vi.fn().mockResolvedValue(TOKENS);
    const seite = (token: string) => (
      <AccessTokenContext.Provider value={token}>
        <SignaturProvider anmelden={anmelden}>
          <Anlegen />
        </SignaturProvider>
      </AccessTokenContext.Provider>
    );
    const { rerender } = render(seite("alt"));

    fireEvent.click(screen.getByRole("button", { name: "Anlegen" }));
    await screen.findByRole("dialog", { name: /Anlage/ });
    rerender(seite("neu")); // stille Erneuerung, während der Dialog offen ist
    fireEvent.click(screen.getByRole("button", { name: /unterschreiben/ }));

    expect(await screen.findByText("angelegt M-1")).toBeInTheDocument();
    expect(sitzungen).toEqual(["Bearer alt", "Bearer neu"]);
  });
});
