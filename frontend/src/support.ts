// What the UI needs from a browser (Stage 9a, plan decision 8). A browser without one of these gets a page asking
// for an update, never a UI that could show a rounded amount.

const SAMPLE = "12345678901234567891";

function readsExactly(): boolean {
  let source: string | undefined;
  JSON.parse(SAMPLE, ((_key: string, value: unknown, context?: { source?: string }) => {
    source = context?.source;
    return value;
  }) as (this: unknown, key: string, value: unknown) => unknown);
  return source === SAMPLE;
}

function writesExactly(): boolean {
  return typeof JSON.rawJSON === "function" && JSON.stringify({ a: JSON.rawJSON(SAMPLE) }) === `{"a":${SAMPLE}}`;
}

function formatsDecimals(): boolean {
  const text = new Intl.NumberFormat("en-US").format(`${SAMPLE}.25` as `${number}`);
  return text === "12,345,678,901,234,567,891.25";
}

const CHECKS: [string, () => boolean][] = [
  ["JSON source text", readsExactly],
  ["JSON.rawJSON", writesExactly],
  ["exact decimal formatting", formatsDecimals],
  ["AbortSignal.any", () => typeof AbortSignal.any === "function"],
  ["crypto.getRandomValues", () => typeof crypto.getRandomValues === "function"],
];

/** The features this browser lacks; empty when it can run the UI. */
export function missingFeatures(): string[] {
  return CHECKS.filter(([, check]) => {
    try {
      return !check();
    } catch {
      return true;
    }
  }).map(([name]) => name);
}
