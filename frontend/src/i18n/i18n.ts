// Messages and plurals (Stage 9a). English is the only catalog so far; the formatting locale is the browser's.

import { en } from "./messages.en";

export type MessageKey = keyof typeof en;
export type Params = Record<string, string | number>;

const catalog: Record<MessageKey, string> = en;

/** ``template`` with {name} filled from params. An unknown parameter stays as written, so a mistake shows. */
export function fill(template: string, params: Params = {}): string {
  return template.replace(/\{(\w+)\}/g, (whole, name: string) => {
    const value = params[name];
    return value === undefined ? whole : String(value);
  });
}

/** The message, with {name} filled from params. */
export function t(key: MessageKey, params: Params = {}): string {
  return fill(catalog[key], params);
}

/** Stage 17d-2: a page loaded on demand keeps its own messages with it, so the shell doesn't carry them: this makes its
 * ``t``, typed by its catalog's keys. */
export function messagesOf<C extends Record<string, string>>(own: C): (key: keyof C & string, params?: Params) => string {
  return (key, params = {}) => fill(own[key] ?? key, params);
}

/** The browser's locale, for numbers, money and dates. */
export function locale(): string {
  return typeof navigator !== "undefined" && navigator.language ? navigator.language : "en-US";
}
