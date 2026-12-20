// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { AuthProvider } from "react-oidc-context";
import { BrowserRouter } from "react-router-dom";

import { createQueryClient } from "./api/queryClient";
import { AuthenticatedApp } from "./AuthenticatedApp";
import { AuthGate } from "./auth/AuthGate";
import { oidcSettings } from "./auth/oidc";
import { CALLBACK_PFAD, signaturCallback } from "./auth/signaturAnmeldung";
import { FullPageMessage } from "./components/FullPageMessage";
import { RuntimeConfigContext, keycloakUsersUrl, loadConfig } from "./config";
import i18n from "./i18n";
import "./index.css";

const queryClient = createQueryClient();

const rootElement = document.getElementById("root");
if (!rootElement) throw new Error("#root fehlt in index.html");
const root = createRoot(rootElement);

async function bootstrap() {
  try {
    const config = await loadConfig();
    if (window.location.pathname === CALLBACK_PFAD) {
      // Popup der Anmeldung zur elektronischen Signatur: Ergebnis ans Hauptfenster, fertig.
      await signaturCallback(config);
      return;
    }
    root.render(
      <StrictMode>
        <RuntimeConfigContext.Provider
          value={{ ...config, keycloakUsersUrl: keycloakUsersUrl(config.oidcAuthority) }}
        >
          <AuthProvider {...oidcSettings(config)}>
            <QueryClientProvider client={queryClient}>
              <AuthGate>
                {/* Router erst nach dem Login – er liest dann die bereits bereinigte URL. */}
                <BrowserRouter>
                  <AuthenticatedApp />
                </BrowserRouter>
              </AuthGate>
            </QueryClientProvider>
          </AuthProvider>
        </RuntimeConfigContext.Provider>
      </StrictMode>,
    );
  } catch (error) {
    root.render(
      <FullPageMessage
        title={i18n.t("common.configError")}
        detail={error instanceof Error ? error.message : String(error)}
      />,
    );
  }
}

void bootstrap();
