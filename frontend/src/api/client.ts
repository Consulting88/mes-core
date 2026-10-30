// SPDX-FileCopyrightText: 2026 Tedex
// SPDX-License-Identifier: AGPL-3.0-or-later

import { createContext, useContext, useMemo } from "react";

export interface FieldError {
  feld: string;
  meldung: string;
}

interface ProblemDetails {
  title?: string;
  detail?: string;
  errors?: FieldError[];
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

export type Query = Record<string, string | number | boolean | null | undefined>;
type Method = "GET" | "POST" | "PATCH" | "PUT";

interface RequestOptions {
  body?: unknown;
  /** Version des gelesenen Datensatzes – wird als If-Match gesendet (Optimistic Locking). */
  version?: number;
  query?: Query;
}

export async function request<T>(
  method: Method,
  path: string,
  accessToken: string,
  { body, version, query }: RequestOptions = {},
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

  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
  });
  if (!response.ok) {
    const problem = (await response.json().catch(() => ({}))) as ProblemDetails;
    const title = problem.title ?? `HTTP ${String(response.status)}`;
    throw new ApiError(response.status, title, problem.detail ?? title, problem.errors ?? []);
  }
  return (await response.json()) as T;
}

/** Access-Token des angemeldeten Benutzers; in Tests direkt gesetzt. */
export const AccessTokenContext = createContext<string | null>(null);

export function useApi() {
  const token = useContext(AccessTokenContext);
  if (!token) throw new Error("useApi außerhalb von AccessTokenContext");
  return useMemo(
    () => ({
      get: <T>(path: string, query?: Query) => request<T>("GET", path, token, { query }),
      post: <T>(path: string, body?: unknown, version?: number, query?: Query) =>
        request<T>("POST", path, token, { body, version, query }),
      patch: <T>(path: string, body: unknown, version: number) =>
        request<T>("PATCH", path, token, { body, version }),
      put: <T>(path: string, body: unknown, version: number) =>
        request<T>("PUT", path, token, { body, version }),
    }),
    [token],
  );
}
