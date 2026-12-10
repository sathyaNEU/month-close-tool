import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { request } from "./client";
import { ApiError, describe as describeProblem } from "./problem";

type Handler = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

function answer(status: number, body: string, headers: Record<string, string> = {}): Response {
  return new Response(body, { status, headers: { "Content-Type": "application/json", ...headers } });
}

let calls: { url: string; init: RequestInit | undefined }[] = [];

function serve(...responses: (Response | Error)[]): void {
  const queue = [...responses];
  const handler: Handler = (input, init) => {
    calls.push({ url: input instanceof Request ? input.url : input.toString(), init });
    const next = queue.shift();
    if (next === undefined) throw new Error("no more answers");
    return next instanceof Error ? Promise.reject(next) : Promise.resolve(next);
  };
  vi.stubGlobal("fetch", vi.fn(handler));
}

beforeEach(() => {
  calls = [];
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function header(i: number, name: string): string | undefined {
  return (calls[i]?.init?.headers as Record<string, string> | undefined)?.[name];
}

describe("the API client", () => {
  it("reads money exactly and returns the ETag", async () => {
    serve(answer(200, '{"total_debit_minor": 1152921504606846977}', { ETag: '"4-abc"' }));
    const got = await request<{ total_debit_minor: bigint }>("/api/v1/journals/x", { query: { a: 1, b: undefined } });
    expect(got.data.total_debit_minor).toBe(2n ** 60n + 1n);
    expect(got.etag).toBe('"4-abc"');
    expect(calls[0]?.url).toBe("/api/v1/journals/x?a=1");
  });

  it("repeats a query parameter for each value of a list, and leaves out an empty list", async () => {
    serve(answer(200, '{"items": []}'));
    await request("/api/v1/matching/sets/s/items", { query: { entity_id: "US01", status: ["open", "in_transit"], role: [] } });
    expect(calls[0]?.url).toBe("/api/v1/matching/sets/s/items?entity_id=US01&status=open&status=in_transit");
  });

  it("sends a POST's body exactly, with If-Match and an Idempotency-Key", async () => {
    serve(answer(201, "{}"));
    await request("/api/v1/journals", { method: "POST", body: { amount_minor: 2n ** 60n }, ifMatch: '"1-a"' });
    expect(calls[0]?.init?.body).toBe('{"amount_minor":1152921504606846976}');
    expect(header(0, "If-Match")).toBe('"1-a"');
    expect(header(0, "Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("sends a file as it is, with its own content type, and the same file on a retry", async () => {
    serve(answer(503, '{"title": "Busy", "status": 503}', { "Retry-After": "1" }), answer(201, "{}"));
    const file = new Blob(["journal_key,amount\nJ1,1.00\n"], { type: "application/octet-stream" });
    const pending = request("/api/v1/journal-imports", { method: "POST", file: { data: file, contentType: "text/csv" } });
    await vi.advanceTimersByTimeAsync(1000);
    await pending;
    expect(calls.map((c) => c.init?.body)).toEqual([file, file]);
    expect(header(0, "Content-Type")).toBe("text/csv");
    expect(header(1, "Idempotency-Key")).toBe(header(0, "Idempotency-Key"));
  });

  it("retries a busy 503 with the same key, after its Retry-After", async () => {
    serve(answer(503, '{"title": "The database is busy", "status": 503}', { "Retry-After": "2" }), answer(200, "{}"));
    const pending = request("/api/v1/journals/x:approve", { method: "POST" });
    await vi.advanceTimersByTimeAsync(2000);
    await pending;
    expect(calls).toHaveLength(2);
    expect(header(1, "Idempotency-Key")).toBe(header(0, "Idempotency-Key"));
  });

  it("retries a GET that got no answer, but not a PUT", async () => {
    serve(new TypeError("offline"), answer(200, "{}"));
    const pending = request("/api/v1/whoami");
    await vi.advanceTimersByTimeAsync(1000);
    await pending;
    expect(calls).toHaveLength(2);
    serve(new TypeError("offline"));
    await expect(request("/api/v1/journals/x", { method: "PUT", body: {} })).rejects.toMatchObject({
      status: 0,
    });
  });

  it("throws the problem, and says what to do about it", async () => {
    serve(
      answer(412, '{"type": "urn:close:problem:precondition-failed", "title": "It has changed", "status": 412, "request_id": "r-1"}'),
    );
    const error = await request("/api/v1/journals/x:submit", { method: "POST" }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).kind).toBe("precondition-failed");
    const said = describeProblem(error);
    expect(said.title).toBe("Someone changed this");
    expect(said.reference).toBe("r-1");
  });

  it("describes an answer that isn't a problem document", async () => {
    serve(new Response("<html>bad gateway</html>", { status: 502, statusText: "Bad Gateway" }));
    const error = await request("/api/v1/whoami").catch((e: unknown) => e);
    expect((error as ApiError).status).toBe(502);
    expect(describeProblem(error).title).toBe("The server had a problem");
  });
});
