// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { App } from "./App";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("App", () => {
  it("leitet von / auf das Werkerterminal um", () => {
    renderAt("/");

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Werkerterminal");
  });

  it("zeigt die deutsche Hauptnavigation", () => {
    renderAt("/terminal");

    const nav = screen.getByRole("navigation", { name: "Hauptnavigation" });
    expect(nav).toHaveTextContent("Stammdaten");
    expect(nav).toHaveTextContent("OEE-Dashboard");
  });

  it.each([
    ["/admin", "Stammdaten"],
    ["/dashboard", "OEE-Dashboard"],
  ])("rendert %s", (path, heading) => {
    renderAt(path);

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(heading);
  });
});
