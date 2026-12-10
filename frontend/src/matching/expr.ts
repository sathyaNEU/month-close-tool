/**
 * The rule language in words (Stage 15c). Rules and mappings are stored as JSON trees (`close_contracts.dsl.ast`); the
 * builders show and take them as text, and the two convert exactly both ways.
 *
 * - A call: `coalesce(b.reference_2, b.reference)`, `upper(description)`, `today()`.
 * - A column: `a.amount_minor` in a rule (the side's role, then the field), `amount_text` in a data source's mapping.
 *   A column named `true`, `false` or `null` is written in double quotes: `"null"`.
 * - A literal: `'text'` (a quote inside is doubled: `'it''s'`), `12`, `-3`, `true`, `false`, `0.0125` (a decimal,
 *   kept exactly as written), and any other as `value as type`: `'2026-09-30' as date`, `'5' as decimal`,
 *   `null as string`.
 *
 * The server checks what a builder saves; this only reads and writes the form.
 */

export type ExprType = "string" | "bigint" | "boolean" | "date" | "timestamp" | "decimal";
export interface Lit {
  lit: string | number | boolean | null;
  type: ExprType;
}
export type Expr = { col: string } | Lit | { fn: string; args: Expr[] };

const TYPES: readonly ExprType[] = ["string", "bigint", "boolean", "date", "timestamp", "decimal"];
const RESERVED = new Set(["true", "false", "null"]);
const DECIMAL = /^-?\d+\.\d+$/;
const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;

export class ExprSyntaxError extends Error {
  constructor(
    message: string,
    readonly at: number,
  ) {
    super(`${message} (at ${String(at + 1)})`);
    this.name = "ExprSyntaxError";
  }
}

export function isExpr(value: unknown): value is Expr {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const keys = Object.keys(value);
  if ("col" in value) return keys.length === 1 && typeof value.col === "string";
  if ("fn" in value) {
    const args = (value as { args?: unknown }).args ?? [];
    return typeof value.fn === "string" && Array.isArray(args) && args.every(isExpr);
  }
  if ("lit" in value && "type" in value) return TYPES.includes(value.type as ExprType);
  return false;
}

function quote(text: string): string {
  return `'${text.replaceAll("'", "''")}'`;
}

function printLit({ lit, type }: Lit): string {
  if (type === "string" && typeof lit === "string") return quote(lit);
  if (type === "bigint" && typeof lit === "number") return String(lit);
  if (type === "boolean" && typeof lit === "boolean") return String(lit);
  if (type === "decimal" && typeof lit === "string" && DECIMAL.test(lit)) return lit;
  const value = lit === null ? "null" : typeof lit === "string" ? quote(lit) : String(lit);
  return `${value} as ${type}`;
}

/** The expression as text. */
export function printExpr(expr: Expr): string {
  if ("col" in expr) {
    const dot = expr.col.indexOf(".");
    const name = dot < 0 ? expr.col : expr.col.slice(dot + 1);
    const shown = RESERVED.has(name) ? `"${name}"` : name;
    return dot < 0 ? shown : `${expr.col.slice(0, dot)}.${shown}`;
  }
  if ("fn" in expr) return `${expr.fn}(${expr.args.map(printExpr).join(", ")})`;
  return printLit(expr);
}

class Reader {
  at = 0;

  constructor(readonly text: string) {}

  skip(): void {
    while (this.at < this.text.length && /\s/.test(this.text[this.at] ?? "")) this.at += 1;
  }

  peek(): string {
    this.skip();
    return this.text[this.at] ?? "";
  }

  expect(char: string): void {
    if (this.peek() !== char) throw new ExprSyntaxError(`expected ${char}`, this.at);
    this.at += 1;
  }

  word(): string {
    this.skip();
    const found = /^[A-Za-z_][A-Za-z0-9_]*/.exec(this.text.slice(this.at));
    if (found === null) throw new ExprSyntaxError("expected a name", this.at);
    this.at += found[0].length;
    return found[0];
  }

  string(): string {
    this.expect("'");
    let out = "";
    for (;;) {
      const char = this.text[this.at];
      if (char === undefined) throw new ExprSyntaxError("a text that never ends: a closing ' is missing", this.at);
      this.at += 1;
      if (char === "'") {
        if (this.text[this.at] !== "'") return out;
        this.at += 1;
      }
      out += char;
    }
  }

  quotedName(): string {
    this.expect('"');
    const end = this.text.indexOf('"', this.at);
    if (end < 0) throw new ExprSyntaxError('a closing " is missing', this.at);
    const name = this.text.slice(this.at, end);
    if (!NAME.test(name)) throw new ExprSyntaxError("not a column's name", this.at);
    this.at = end + 1;
    return name;
  }

  number(): Lit {
    this.skip();
    const found = /^-?\d+(\.\d+)?/.exec(this.text.slice(this.at));
    if (found === null) throw new ExprSyntaxError("expected a number", this.at);
    this.at += found[0].length;
    if (found[1] !== undefined) return { lit: found[0], type: "decimal" };
    const value = Number(found[0]);
    if (!Number.isSafeInteger(value)) throw new ExprSyntaxError("a whole number too large to keep exactly", this.at);
    return { lit: value, type: "bigint" };
  }
}

function literalOrColumn(r: Reader): Expr {
  const char = r.peek();
  let value: Lit | undefined;
  if (char === "'") value = { lit: r.string(), type: "string" };
  else if (char === "-" || /\d/.test(char)) value = r.number();
  else if (char === '"') return { col: r.quotedName() };
  else {
    const start = r.at;
    const name = r.word();
    if (name === "true" || name === "false") value = { lit: name === "true", type: "boolean" };
    else if (name === "null") value = { lit: null, type: "string" };
    else if (r.peek() === "(") {
      r.expect("(");
      const args: Expr[] = [];
      if (r.peek() !== ")") {
        for (;;) {
          args.push(expression(r));
          if (r.peek() !== ",") break;
          r.expect(",");
        }
      }
      r.expect(")");
      if (!/^[a-z][a-z0-9_]*$/.test(name)) throw new ExprSyntaxError("a function's name is in lower case", start);
      return { fn: name, args };
    } else if (r.peek() === "." && /^[abc]$/.test(name)) {
      r.expect(".");
      const field = r.peek() === '"' ? r.quotedName() : r.word();
      return { col: `${name}.${field}` };
    } else return { col: name };
  }
  const save = r.at;
  r.skip();
  if (/^as\b/.test(r.text.slice(r.at))) {
    r.at += 2;
    const at = r.at;
    const type = r.word();
    if (!TYPES.includes(type as ExprType)) throw new ExprSyntaxError(`not a type: ${type}`, at);
    return { lit: value.lit, type: type as ExprType };
  }
  r.at = save;
  if (value.lit === null) throw new ExprSyntaxError("null needs its type: null as string", save);
  return value;
}

function expression(r: Reader): Expr {
  return literalOrColumn(r);
}

/** The expression a text says, or an {@link ExprSyntaxError} saying where it stops making sense. */
export function parseExpr(text: string): Expr {
  const r = new Reader(text);
  if (r.peek() === "") throw new ExprSyntaxError("an expression is needed", 0);
  const expr = expression(r);
  if (r.peek() !== "") throw new ExprSyntaxError("unexpected text after the expression", r.at);
  return expr;
}
