// The API's JSON, read and written with exact money (Stage 9a, plan decision 4).
//
// Every integer in a field named *_minor is an amount in minor units. A browser's JSON.parse rounds integers past
// 2**53 - 1 without a word, so those fields are read from their source text into a BigInt, and BigInts are written
// back as raw JSON numbers. Both need JSON.parse's source-text reviver and JSON.rawJSON, which every supported
// browser has (support.ts refuses the others).

interface ReviverContext {
  source?: string;
}
type SourceReviver = (this: unknown, key: string, value: unknown, context?: ReviverContext) => unknown;

declare global {
  interface JSON {
    rawJSON(text: string): unknown;
    isRawJSON(value: unknown): boolean;
  }
}

const INTEGER = /^-?(0|[1-9]\d*)$/;

export function isMoneyKey(key: string): boolean {
  return key.endsWith("_minor");
}

const revive: SourceReviver = (key, value, context) => {
  if (typeof value !== "number" || !isMoneyKey(key)) return value;
  const source = context?.source;
  if (source === undefined || !INTEGER.test(source)) {
    throw new SyntaxError(`${key} is not an integer amount: ${source ?? String(value)}`);
  }
  return BigInt(source);
};

/** Parse the API's JSON, with every *_minor integer as a BigInt. */
export function parseJson(text: string): unknown {
  return JSON.parse(text, revive);
}

/** Write JSON for the API, with BigInts as exact JSON numbers; ``space`` indents it for people (Stage 9c). */
export function stringifyJson(value: unknown, space?: number): string {
  return JSON.stringify(value, (_key, v: unknown) => (typeof v === "bigint" ? JSON.rawJSON(v.toString()) : v), space);
}
