// Numbers, money and dates for people, through the browser's Intl (Stage 9a, plan decision 4).
//
// Money stays a BigInt of minor units until it is shown. Intl.NumberFormat formats an exact decimal string, so an
// amount is never rounded on its way to the screen, whatever its size.

import { locale } from "./i18n";

/** "123456" minor units at exponent 2 -> "1234.56": an exact decimal string. */
export function minorToDecimal(minor: bigint, exponent: number): string {
  const negative = minor < 0n;
  const digits = (negative ? -minor : minor).toString();
  if (exponent === 0) return `${negative ? "-" : ""}${digits}`;
  const padded = digits.padStart(exponent + 1, "0");
  return `${negative ? "-" : ""}${padded.slice(0, -exponent)}.${padded.slice(-exponent)}`;
}

type Decimal = `${number}`;

function numberFormat(options: Intl.NumberFormatOptions): (value: Decimal) => string {
  const formatter = new Intl.NumberFormat(locale(), options);
  return (value) => formatter.format(value);
}

/** An amount with its currency, for example "$1,234.56". */
export function formatMoney(minor: bigint, currency: string, exponent: number): string {
  const format = numberFormat({
    style: "currency",
    currency,
    minimumFractionDigits: exponent,
    maximumFractionDigits: exponent,
  });
  return format(minorToDecimal(minor, exponent) as Decimal);
}

/** An amount without its currency, for columns that name the currency once, for example "1,234.56". */
export function formatAmount(minor: bigint, exponent: number): string {
  const format = numberFormat({ minimumFractionDigits: exponent, maximumFractionDigits: exponent });
  return format(minorToDecimal(minor, exponent) as Decimal);
}

function separators(): { group: string; decimal: string } {
  const parts = new Intl.NumberFormat(locale()).formatToParts(12345.6);
  return {
    group: parts.find((p) => p.type === "group")?.value ?? ",",
    decimal: parts.find((p) => p.type === "decimal")?.value ?? ".",
  };
}

/** What someone typed as an amount, in minor units; null if it isn't one, or has more decimals than the currency. */
export function parseAmount(text: string, exponent: number): bigint | null {
  const { group, decimal } = separators();
  const compact = text.trim().replace(/[\s  ]/g, "").split(group).join("");
  if (compact === "") return null;
  const [whole = "", fraction = "", ...rest] = compact.split(decimal);
  if (rest.length > 0 || !/^\d*$/.test(whole) || !/^\d*$/.test(fraction)) return null;
  if (whole === "" && fraction === "") return null;
  if (fraction.length > exponent) return null;
  return BigInt(`${whole || "0"}${fraction.padEnd(exponent, "0")}`);
}

/** A minor-unit amount as someone would type it, for an input's starting value, for example "1234.56" in en-US. */
export function amountInput(minor: bigint, exponent: number): string {
  const { decimal } = separators();
  return minorToDecimal(minor, exponent).replace(".", decimal);
}

function utc(isoDate: string): Date {
  const [y = 1970, m = 1, d = 1] = isoDate.slice(0, 10).split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

/** A calendar date ("2026-12-09"), the same wherever the reader is: "Dec 9, 2026". */
export function formatDate(isoDate: string): string {
  return new Intl.DateTimeFormat(locale(), { dateStyle: "medium", timeZone: "UTC" }).format(utc(isoDate));
}

/** A moment, in the reader's time zone: "Dec 9, 2026, 3:40 AM". */
export function formatDateTime(isoTimestamp: string): string {
  return new Intl.DateTimeFormat(locale(), { dateStyle: "medium", timeStyle: "short" }).format(new Date(isoTimestamp));
}

/** A period ("2026-12"): "December 2026". */
export function formatPeriod(period: string): string {
  return new Intl.DateTimeFormat(locale(), { month: "long", year: "numeric", timeZone: "UTC" }).format(
    utc(`${period}-01`),
  );
}

/** How long ago, in words: "3 hours ago". */
export function formatAgo(isoTimestamp: string, now: Date = new Date()): string {
  const seconds = (new Date(isoTimestamp).getTime() - now.getTime()) / 1000;
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86400],
    ["hour", 3600],
    ["minute", 60],
  ];
  const format = new Intl.RelativeTimeFormat(locale(), { numeric: "auto" });
  for (const [unit, size] of units) {
    if (Math.abs(seconds) >= size) return format.format(Math.round(seconds / size), unit);
  }
  return format.format(0, "minute");
}

/** A currency's minor-unit exponent as ISO 4217 has it (2 for USD, 0 for JPY, 3 for KWD), from the browser's own
 * currency data (Stage 15b); 2 for a code it doesn't know, such as XXX. */
export function currencyExponent(currency: string): number {
  try {
    return new Intl.NumberFormat("en", { style: "currency", currency }).resolvedOptions().maximumFractionDigits ?? 2;
  } catch {
    return 2;
  }
}
