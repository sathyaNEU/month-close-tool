// The API client (Stage 9a): one function every call goes through.
//
// - JSON is read and written with exact money (json.ts).
// - Errors are RFC 9457 problems, thrown as ApiError (problem.ts).
// - A POST carries an Idempotency-Key, made once per action and reused by its retries, so a retry never acts twice.
// - A 503 (the database or the read path was busy; the server changed nothing) is retried after its Retry-After.
//   So is a request that got no answer, when repeating it is safe: a GET, or a POST with its key.
// - Every request ends after 30 seconds, or when the caller gives up.

import { newId } from "./ids";
import { parseJson, stringifyJson } from "./json";
import { ApiError, NETWORK, type Problem } from "./problem";

export interface Answer<T> {
  data: T;
  etag: string | null;
  status: number;
}

/** A query parameter's value; a list repeats the parameter, once per value (Stage 15b). */
export type QueryValue = string | number | boolean | null | undefined | readonly string[];

export interface Call {
  method?: "GET" | "POST" | "PUT";
  query?: Record<string, QueryValue>;
  body?: unknown;
  /** A file sent as it is, with its content type, in place of a JSON body. */
  file?: { data: Blob; contentType: string };
  ifMatch?: string | undefined;
  idempotencyKey?: string;
  signal?: AbortSignal | undefined;
}

export const ATTEMPTS = 3;
export const TIMEOUT_MS = 30_000;
const MAX_WAIT_MS = 5_000;

const sleep = (ms: number, signal?: AbortSignal): Promise<void> =>
  new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(signal.reason as Error);
    });
  });

function url(path: string, query: Record<string, QueryValue> = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (typeof value === "object" && value !== null) {
      for (const each of value) params.append(key, each);
    } else if (value !== undefined && value !== null && value !== "") {
      params.set(key, String(value));
    }
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

function wait(response: Response, attempt: number): number {
  const header = Number(response.headers.get("Retry-After"));
  const ms = Number.isFinite(header) && header > 0 ? header * 1000 : 250 * 2 ** attempt;
  return Math.min(ms, MAX_WAIT_MS);
}

function problemFrom(response: Response, text: string): Problem {
  try {
    const body = parseJson(text) as Partial<Problem>;
    if (typeof body.title === "string") return { type: "about:blank", ...body, status: response.status } as Problem;
  } catch {
    // not a problem document: described below
  }
  return { type: "about:blank", title: response.statusText || "Error", status: response.status };
}

/** Send one request to the API and read its answer. */
export async function request<T>(path: string, call: Call = {}): Promise<Answer<T>> {
  const method = call.method ?? "GET";
  const key = method === "POST" ? (call.idempotencyKey ?? newId()) : undefined;
  const headers: Record<string, string> = { Accept: "application/json, application/problem+json" };
  if (call.file !== undefined) headers["Content-Type"] = call.file.contentType;
  else if (call.body !== undefined) headers["Content-Type"] = "application/json";
  if (call.ifMatch !== undefined) headers["If-Match"] = call.ifMatch;
  if (key !== undefined) headers["Idempotency-Key"] = key;
  const repeatable = method === "GET" || key !== undefined;
  const body = call.file?.data ?? (call.body === undefined ? null : stringifyJson(call.body)); // a Blob can be sent again

  for (let attempt = 1; ; attempt += 1) {
    const signals = [AbortSignal.timeout(TIMEOUT_MS), ...(call.signal ? [call.signal] : [])];
    let response: Response;
    try {
      response = await fetch(url(path, call.query), {
        method,
        headers,
        body,
        credentials: "same-origin",
        cache: "no-store",
        signal: AbortSignal.any(signals),
      });
    } catch (error) {
      if (call.signal?.aborted) throw error;
      if (repeatable && attempt < ATTEMPTS) {
        await sleep(250 * 2 ** attempt, call.signal);
        continue;
      }
      throw new ApiError({ type: "about:blank", title: "No answer", status: NETWORK, detail: String(error) });
    }
    if (response.status === 503 && attempt < ATTEMPTS) {
      await sleep(wait(response, attempt), call.signal); // a busy 503 changed nothing, whatever the method
      continue;
    }
    const text = await response.text();
    if (!response.ok) throw new ApiError(problemFrom(response, text));
    return { data: (text ? parseJson(text) : null) as T, etag: response.headers.get("ETag"), status: response.status };
  }
}
