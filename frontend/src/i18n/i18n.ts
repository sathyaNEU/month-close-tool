// Messages and plurals (Stage 9a). English is the only catalog so far; the formatting locale is the browser's.

import { en } from "./messages.en";

export type MessageKey = keyof typeof en;
export type Params = Record<string, string | number>;

const catalog: Record<MessageKey, string> = en;

/** The message, with {name} filled from params. An unknown parameter stays as written, so a mistake shows. */
export function t(key: MessageKey, params: Params = {}): string {
  return catalog[key].replace(/\{(\w+)\}/g, (whole, name: string) => {
    const value = params[name];
    return value === undefined ? whole : String(value);
  });
}

/** The browser's locale, for numbers, money and dates. */
export function locale(): string {
  return typeof navigator !== "undefined" && navigator.language ? navigator.language : "en-US";
}
