// RFC 9457 problem details, as the API answers every error, and what to tell people about one (Stage 9a).

import { t } from "../i18n/i18n";

export interface Issue {
  code: string;
  path: string;
  message: string;
}

/** A command of a batch that didn't hold (Stage 15d): its place in the batch, and why. */
export interface Refusal {
  index: number;
  status: number;
  title: string;
  detail?: string | null;
}

export interface Problem {
  type: string;
  title: string;
  status: number;
  detail?: string;
  instance?: string;
  request_id?: string;
  issues?: Issue[];
  current_etag?: string;
  refusals?: Refusal[];
}

/** An answer that wasn't a success: the problem, or one made up for a network failure. */
export class ApiError extends Error {
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(`${problem.status} ${problem.title}${problem.detail ? `: ${problem.detail}` : ""}`);
    this.name = "ApiError";
    this.problem = problem;
  }

  get status(): number {
    return this.problem.status;
  }

  get kind(): string {
    return this.problem.type.replace(/^urn:close:problem:/, "");
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export const NETWORK = 0; // the status of a request that got no answer

type Said = "unexpected" | "network" | "server" | "busy" | "signedOut" | "forbidden" | "notFound" | "sod" | "changed" | "invalid";
const BY_KIND: Partial<Record<string, Said>> = {
  "precondition-failed": "changed",
  "sod-violation": "sod",
  forbidden: "forbidden",
  "not-found": "notFound",
  busy: "busy",
};
const OWN_WORDS = new Set<Said>(["network", "server", "changed"]); // the server's detail would only confuse here

function said(error: ApiError): Said | undefined {
  const status = error.status;
  return (
    BY_KIND[error.kind] ??
    (status === NETWORK
      ? "network"
      : status === 401
        ? "signedOut"
        : status === 422
          ? "invalid"
          : status >= 500
            ? "server"
            : undefined)
  );
}

/** A heading and a sentence saying what happened and what to do, for people rather than for logs. */
export function describe(error: unknown): { title: string; detail: string; reference?: string } {
  if (!isApiError(error)) return { title: t("problem.unexpected.title"), detail: t("problem.unexpected.detail") };
  const p = error.problem;
  const key = said(error);
  const title = key === undefined ? p.title : t(`problem.${key}.title`);
  const ownDetail = key === undefined ? "" : t(`problem.${key}.detail`);
  const detail = key !== undefined && OWN_WORDS.has(key) ? ownDetail : (p.detail ?? ownDetail);
  return p.request_id === undefined ? { title, detail } : { title, detail, reference: p.request_id };
}
