// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router-dom";

import { AccessTokenContext, herunterladen, useApi } from "../api/client";
import { MeContext } from "../auth/me";
import { ErrorBanner } from "../components/ui";
import { PLUGINS_URL, importieren, usePluginSeiten, type ModulLader } from "./pluginSeiten";

/** Hängt die Seite eines Plugins ein: lädt sein ES-Modul und ruft ``mount``. */
export function PluginSeite({ laden = importieren }: { laden?: ModulLader }) {
  const { plugin = "", seite = "" } = useParams();
  const { t, i18n } = useTranslation();
  const plugins = usePluginSeiten();
  const api = useApi();
  const token = useContext(AccessTokenContext);
  // Nicht als Abhängigkeit des Effekts: Ein erneuertes Token darf die Seite nicht neu einhängen.
  const aktuellesToken = useRef(token);
  useLayoutEffect(() => {
    aktuellesToken.current = token;
  }, [token]);
  const me = useContext(MeContext);
  const element = useRef<HTMLDivElement>(null);
  const [fehler, setFehler] = useState<unknown>(null);

  const info = plugins.data?.find((p) => p.name === plugin);
  const erlaubt = info?.seiten.some((s) => s.pfad === seite) ?? false;
  const skript = erlaubt ? info?.skript : null;

  useEffect(() => {
    const ziel = element.current;
    if (!skript || !ziel) return;
    let aufraeumen: (() => void) | undefined;
    let aktiv = true;
    setFehler(null);
    laden(new URL(skript, window.location.origin).href)
      .then((modul) => {
        if (!aktiv) return;
        const ergebnis = modul.mount(ziel, {
          seite,
          sprache: i18n.language,
          basis: `${PLUGINS_URL}/${plugin}`,
          benutzer: me ? { username: me.username, name: me.name, roles: me.roles } : null,
          api,
          herunterladen: (path, dateiname, query) =>
            herunterladen(path, aktuellesToken.current ?? "", dateiname, query),
        });
        aufraeumen = typeof ergebnis === "function" ? ergebnis : undefined;
      })
      .catch((error: unknown) => {
        if (aktiv) setFehler(error);
      });
    return () => {
      aktiv = false;
      aufraeumen?.();
    };
  }, [skript, seite, plugin, laden, api, me, i18n.language]);

  if (plugins.isPending) return <p>{t("common.loading")}</p>;
  if (plugins.error) return <ErrorBanner error={plugins.error} />;
  if (!erlaubt) {
    return <ErrorBanner error={new Error(t("plugins.seiteUnbekannt", { plugin, seite }))} />;
  }
  return (
    <section>
      {fehler !== null && <ErrorBanner error={fehler} />}
      <div ref={element} data-plugin={plugin} />
    </section>
  );
}
