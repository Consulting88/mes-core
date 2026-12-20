// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { createContext, useContext, useLayoutEffect, useMemo, useRef } from "react";

import i18n from "../i18n";

export interface FieldError {
  feld: string;
  meldung: string;
}

/** Vom Plugin verlangte Signatur (HTTP 428). */
export interface SignaturAnforderung {
  bedeutung: string;
  hinweis: string;
  plugin?: string | null;
  /** Einmalige ID; sie geht als ``nonce`` in die Anmeldung des Unterzeichners. */
  anforderung: string;
}

/** Tokens einer neuen Anmeldung: Access-Token und ID-Token (bestätigt die ``nonce``). */
export interface SignaturTokens {
  token: string;
  nachweis: string;
}

/** Geleistete Signatur zu einer Anforderung. */
export interface SignaturDaten extends SignaturTokens {
  anforderung: string;
  bedeutung: string;
  kommentar: string;
}

interface ProblemDetails {
  title?: string;
  detail?: string;
  errors?: FieldError[];
  signatur?: SignaturAnforderung;
}

/** Fehlerantwort der API (RFC 9457). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly title: string,
    message: string,
    readonly errors: FieldError[] = [],
  ) {
    super(message);
  }
}

/** Server nicht erreichbar oder keine Antwort: ob die Anfrage ankam, ist offen. */
export class NetzwerkError extends Error {}

export class SignaturErforderlichError extends ApiError {
  constructor(
    title: string,
    readonly anforderung: SignaturAnforderung,
  ) {
    super(428, title, anforderung.hinweis);
  }
}

/** Holt eine Signatur ein (Dialog + erneute Anmeldung); ``null`` = abgebrochen. */
export type Signieren = (
  anforderung: SignaturAnforderung,
  wiederholt: boolean,
) => Promise<SignaturDaten | null>;

export const SignaturContext = createContext<Signieren | null>(null);

export type Query = Record<string, string | number | boolean | null | undefined>;
type Method = "GET" | "POST" | "PATCH" | "PUT";

interface RequestOptions {
  body?: unknown;
  /** Version des gelesenen Datensatzes – wird als If-Match gesendet (Optimistic Locking). */
  version?: number;
  query?: Query;
  signatur?: SignaturDaten;
}

export async function request<T>(
  method: Method,
  path: string,
  accessToken: string,
  { body, version, query, signatur }: RequestOptions = {},
): Promise<T> {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  const headers: Record<string, string> = {
    Authorization: `Bearer ${accessToken}`,
    Accept: "application/json",
  };
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
  if (version !== undefined) headers["If-Match"] = `"${String(version)}"`;
  if (signatur) {
    headers["X-MES-Signatur"] = signatur.token;
    headers["X-MES-Signatur-Nachweis"] = signatur.nachweis;
    headers["X-MES-Signatur-Anforderung"] = signatur.anforderung;
    headers["X-MES-Signatur-Bedeutung"] = encodeURIComponent(signatur.bedeutung);
    headers["X-MES-Signatur-Kommentar"] = encodeURIComponent(signatur.kommentar);
  }

  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
  }).catch(() => {
    throw new NetzwerkError(
      i18n.t(method === "GET" ? "errors.netzwerkLesen" : "errors.netzwerkSchreiben"),
    );
  });
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ProblemDetails;
    const title = problem.title ?? `HTTP ${String(response.status)}`;
    if (response.status === 428 && problem.signatur) {
      throw new SignaturErforderlichError(title, problem.signatur);
    }
    throw new ApiError(response.status, title, problem.detail ?? title, problem.errors ?? []);
  }
  return (await response.json()) as T;
}

/** Lädt eine Datei der API mit Token herunter und bietet sie dem Browser zum Speichern an. */
export async function herunterladen(
  path: string,
  accessToken: string,
  dateiname: string,
  query: Query = {},
): Promise<void> {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  const response = await fetch(url, { headers: { Authorization: `Bearer ${accessToken}` } });
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ProblemDetails;
    const title = problem.title ?? `HTTP ${String(response.status)}`;
    throw new ApiError(response.status, title, problem.detail ?? title, problem.errors ?? []);
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = dateiname;
  link.click();
  URL.revokeObjectURL(link.href);
}

/** Formular für die CSV-Importe. */
export function csvFormular(datei: File | null): FormData {
  if (!datei) throw new Error("Keine Datei gewählt");
  const form = new FormData();
  form.append("datei", datei);
  return form;
}

/** Access-Token des angemeldeten Benutzers; in Tests direkt gesetzt. */
export const AccessTokenContext = createContext<string | null>(null);

/**
 * Schreibt und wiederholt bei HTTP 428 mit Signatur, solange der Benutzer unterschreibt.
 * Ohne ``signieren`` (oder bei Abbruch) bleibt es beim Fehler.
 */
export async function mitSignatur<T>(
  aufruf: (signatur?: SignaturDaten) => Promise<T>,
  signieren: Signieren | null,
): Promise<T> {
  let signatur: SignaturDaten | undefined;
  for (;;) {
    try {
      return await aufruf(signatur);
    } catch (error) {
      if (!(error instanceof SignaturErforderlichError) || !signieren) throw error;
      const neu = await signieren(error.anforderung, signatur !== undefined);
      if (!neu) throw error;
      signatur = neu;
    }
  }
}

export function useApi() {
  const token = useContext(AccessTokenContext);
  const signieren = useContext(SignaturContext);
  if (!token) throw new Error("useApi außerhalb von AccessTokenContext");
  // Immer das neueste Token: Während eines Signaturdialogs läuft das alte ab. Und die API bleibt
  // beim Erneuern dieselbe, sonst würden Plugin-Seiten neu eingehängt und Eingaben gingen verloren.
  const aktuell = useRef(token);
  useLayoutEffect(() => {
    aktuell.current = token;
  }, [token]);
  return useMemo(() => {
    const schreiben = <T>(method: Method, path: string, options: RequestOptions) =>
      mitSignatur(
        (signatur) => request<T>(method, path, aktuell.current, { ...options, signatur }),
        signieren,
      );
    return {
      get: <T>(path: string, query?: Query) => request<T>("GET", path, aktuell.current, { query }),
      post: <T>(path: string, body?: unknown, version?: number, query?: Query) =>
        schreiben<T>("POST", path, { body, version, query }),
      patch: <T>(path: string, body: unknown, version: number) =>
        schreiben<T>("PATCH", path, { body, version }),
      put: <T>(path: string, body: unknown, version: number) =>
        schreiben<T>("PUT", path, { body, version }),
    };
  }, [signieren]);
}
