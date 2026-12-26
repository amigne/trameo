/**
 * Formula columns (#94, ADR 0040): a small expression language computed from the other
 * properties of the page. Mirrored by `server/src/trameo/documents/formula.py`; both run
 * the cases of `formula-cases.json` and must agree.
 *
 *   prop("Price") * prop("Quantity")
 *   if(prop("Done"), "✓", dateBetween(prop("Due"), today(), "days") + " days left")
 *
 * Values are numbers, texts, true/false, dates (`2026-09-03` or `2026-09-03T12:30Z`, UTC)
 * and empty. An empty value goes through number and date operations as empty, counts as
 * "" in text and as false in conditions.
 */

export const MAX_FORMULA = 2000;
const MAX_DEPTH = 64;
// Depth of the tree: a long chain of `+` is deep too (the server walks it recursively).
const MAX_TREE_DEPTH = 200;
// Longest text a formula may build, in characters (#535): each step is checked, so that a
// short formula cannot double a text again and again.
const MAX_TEXT = 100_000;
// Characters of text the formulas of one page may go through, all of them together: past
// it, the remaining ones give the error of a text that is too long.
const MAX_WORK = 2_000_000;
// What each step of a formula counts for.
const STEP = 50;

export interface FormulaDate {
  readonly date: string;
}

export type FormulaValue = number | string | boolean | FormulaDate | null;

/** Static type of a formula's result: how its column is sorted and filtered. */
export type FormulaType = "number" | "text" | "boolean" | "date" | "any";

export type FormulaErrorCode =
  | "syntax"
  | "property"
  | "function"
  | "arguments"
  | "type"
  | "division"
  | "number"
  | "date"
  | "unit"
  | "cycle"
  | "length";

export class FormulaError extends Error {
  constructor(
    readonly code: FormulaErrorCode,
    readonly detail = "",
  ) {
    super(detail ? `${code}: ${detail}` : code);
  }
}

// --- Syntax -----------------------------------------------------------------------------

type Token =
  | { kind: "num"; value: number; at: number; end: number }
  | { kind: "str"; value: string; at: number; end: number }
  | { kind: "id"; value: string; at: number; end: number }
  | { kind: "op"; value: string; at: number; end: number };

export type Node =
  | { k: "lit"; v: number | string | boolean }
  | { k: "call"; name: string; args: Node[] }
  | { k: "prop"; name: string; at: number; end: number }
  | { k: "bin"; op: string; a: Node; b: Node }
  | { k: "not"; a: Node }
  | { k: "neg"; a: Node };

const OPERATORS = ["==", "!=", "<=", ">=", "<", ">", "+", "-", "*", "/", "%", "^", "(", ")", ","];

function tokenize(source: string): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  while (i < source.length) {
    const c = source[i] as string;
    if (/\s/.test(c)) {
      i += 1;
      continue;
    }
    const at = i;
    if (/[0-9]/.test(c)) {
      const match = /^[0-9]+(\.[0-9]+)?/.exec(source.slice(i)) as RegExpExecArray;
      i += match[0].length;
      tokens.push({ kind: "num", value: finite(Number(match[0])), at, end: i });
      continue;
    }
    if (c === '"') {
      let value = "";
      i += 1;
      for (;;) {
        if (i >= source.length) throw new FormulaError("syntax", "unterminated text");
        const d = source[i] as string;
        if (d === '"') break;
        if (d === "\\") {
          const e = source[i + 1];
          if (e === '"' || e === "\\") value += e;
          else if (e === "n") value += "\n";
          else throw new FormulaError("syntax", "unknown escape");
          i += 2;
          continue;
        }
        value += d;
        i += 1;
      }
      i += 1;
      tokens.push({ kind: "str", value, at, end: i });
      continue;
    }
    if (/[A-Za-z_]/.test(c)) {
      const match = /^[A-Za-z_][A-Za-z0-9_]*/.exec(source.slice(i)) as RegExpExecArray;
      i += match[0].length;
      tokens.push({ kind: "id", value: match[0], at, end: i });
      continue;
    }
    const op = OPERATORS.find((o) => source.startsWith(o, i));
    if (!op) throw new FormulaError("syntax", `unexpected “${c}”`);
    i += op.length;
    tokens.push({ kind: "op", value: op, at, end: i });
  }
  return tokens;
}

class Parser {
  #pos = 0;
  #depth = 0;
  constructor(readonly tokens: Token[]) {}

  #peek(): Token | undefined {
    return this.tokens[this.#pos];
  }

  #isOp(value: string): boolean {
    const t = this.#peek();
    return t?.kind === "op" && t.value === value;
  }

  #isWord(value: string): boolean {
    const t = this.#peek();
    return t?.kind === "id" && t.value === value;
  }

  #expect(value: string): void {
    if (!this.#isOp(value)) throw new FormulaError("syntax", `“${value}” expected`);
    this.#pos += 1;
  }

  parse(): Node {
    if (this.tokens.length === 0) throw new FormulaError("syntax", "empty formula");
    const node = this.#or();
    if (this.#pos < this.tokens.length) throw new FormulaError("syntax", "unexpected end");
    return node;
  }

  #nested<T>(read: () => T): T {
    this.#depth += 1;
    if (this.#depth > MAX_DEPTH) throw new FormulaError("syntax", "too deep");
    try {
      return read();
    } finally {
      this.#depth -= 1;
    }
  }

  #or(): Node {
    let node = this.#and();
    while (this.#isWord("or")) {
      this.#pos += 1;
      node = { k: "bin", op: "or", a: node, b: this.#and() };
    }
    return node;
  }

  #and(): Node {
    let node = this.#not();
    while (this.#isWord("and")) {
      this.#pos += 1;
      node = { k: "bin", op: "and", a: node, b: this.#not() };
    }
    return node;
  }

  #not(): Node {
    if (this.#isWord("not")) {
      this.#pos += 1;
      return this.#nested(() => ({ k: "not", a: this.#not() }));
    }
    return this.#compare();
  }

  #compare(): Node {
    const node = this.#add();
    const t = this.#peek();
    if (t?.kind === "op" && ["==", "!=", "<", "<=", ">", ">="].includes(t.value)) {
      this.#pos += 1;
      return { k: "bin", op: t.value, a: node, b: this.#add() };
    }
    return node;
  }

  #add(): Node {
    let node = this.#mul();
    while (this.#isOp("+") || this.#isOp("-")) {
      const op = (this.#peek() as Token).value as string;
      this.#pos += 1;
      node = { k: "bin", op, a: node, b: this.#mul() };
    }
    return node;
  }

  #mul(): Node {
    let node = this.#unary();
    while (this.#isOp("*") || this.#isOp("/") || this.#isOp("%")) {
      const op = (this.#peek() as Token).value as string;
      this.#pos += 1;
      node = { k: "bin", op, a: node, b: this.#unary() };
    }
    return node;
  }

  #unary(): Node {
    if (this.#isOp("-")) {
      this.#pos += 1;
      return this.#nested(() => ({ k: "neg", a: this.#unary() }));
    }
    const base = this.#primary();
    if (this.#isOp("^")) {
      this.#pos += 1;
      return this.#nested(() => ({ k: "bin", op: "^", a: base, b: this.#unary() }));
    }
    return base;
  }

  #primary(): Node {
    const t = this.#peek();
    if (!t) throw new FormulaError("syntax", "unexpected end");
    this.#pos += 1;
    if (t.kind === "num" || t.kind === "str") return { k: "lit", v: t.value };
    if (t.kind === "op" && t.value === "(") {
      const node = this.#nested(() => this.#or());
      this.#expect(")");
      return node;
    }
    if (t.kind === "id") {
      if (t.value === "true" || t.value === "false") return { k: "lit", v: t.value === "true" };
      if (["and", "or", "not"].includes(t.value)) {
        throw new FormulaError("syntax", `unexpected “${t.value}”`);
      }
      this.#expect("(");
      const first = this.#peek();
      const args: Node[] = [];
      if (!this.#isOp(")")) {
        for (;;) {
          args.push(this.#nested(() => this.#or()));
          if (!this.#isOp(",")) break;
          this.#pos += 1;
        }
      }
      this.#expect(")");
      if (t.value === "prop") {
        if (args.length !== 1 || args[0]?.k !== "lit" || typeof args[0].v !== "string") {
          throw new FormulaError("arguments", "prop");
        }
        return { k: "prop", name: args[0].v, at: first?.at ?? t.at, end: first?.end ?? t.end };
      }
      return { k: "call", name: t.value, args };
    }
    throw new FormulaError("syntax", `unexpected “${t.value}”`);
  }
}

/** The syntax tree of a formula; throws a `FormulaError` ("syntax", "arguments"). */
export function parseFormula(source: string): Node {
  if (source.length > MAX_FORMULA) throw new FormulaError("syntax", "too long");
  const node = new Parser(tokenize(source)).parse();
  if (treeDepth(node) > MAX_TREE_DEPTH) throw new FormulaError("syntax", "too deep");
  return node;
}

function treeDepth(node: Node): number {
  let deepest = 0;
  const stack: [Node, number][] = [[node, 1]];
  for (let item = stack.pop(); item; item = stack.pop()) {
    const [n, depth] = item;
    deepest = Math.max(deepest, depth);
    if (n.k === "bin") stack.push([n.a, depth + 1], [n.b, depth + 1]);
    else if (n.k === "not" || n.k === "neg") stack.push([n.a, depth + 1]);
    else if (n.k === "call") for (const arg of n.args) stack.push([arg, depth + 1]);
  }
  return deepest;
}

/** Names of the properties a formula reads. */
export function formulaProperties(node: Node): string[] {
  const out: string[] = [];
  const walk = (n: Node) => {
    if (n.k === "prop") out.push(n.name);
    else if (n.k === "call") n.args.forEach(walk);
    else if (n.k === "bin") {
      walk(n.a);
      walk(n.b);
    } else if (n.k === "not" || n.k === "neg") walk(n.a);
  };
  walk(node);
  return out;
}

const quote = (text: string) => `"${text.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;

/**
 * The formula with its references to a renamed property following the new name (names
 * compared without case); the source unchanged when it does not parse.
 */
export function renameInFormula(source: string, from: string, to: string): string {
  let tokens: Token[];
  try {
    tokens = tokenize(source);
  } catch {
    return source;
  }
  let out = source;
  // From the end, so that the positions before stay valid.
  for (let i = tokens.length - 1; i >= 3; i--) {
    const [name, open, arg, close] = [tokens[i - 3], tokens[i - 2], tokens[i - 1], tokens[i]];
    if (
      name?.kind === "id" &&
      name.value === "prop" &&
      open?.kind === "op" &&
      open.value === "(" &&
      arg?.kind === "str" &&
      close?.kind === "op" &&
      close.value === ")" &&
      arg.value.toLowerCase() === from.toLowerCase()
    ) {
      out = out.slice(0, arg.at) + quote(to) + out.slice(arg.end);
    }
  }
  return out;
}

// --- Functions --------------------------------------------------------------------------

/** Functions of the language, for the documentation and the editor's help. */
export const FORMULA_FUNCTIONS = [
  "if",
  "empty",
  "abs",
  "round",
  "floor",
  "ceil",
  "sqrt",
  "min",
  "max",
  "toNumber",
  "length",
  "upper",
  "lower",
  "trim",
  "contains",
  "replace",
  "concat",
  "slice",
  "toText",
  "today",
  "now",
  "date",
  "dateAdd",
  "dateBetween",
  "year",
  "month",
  "day",
  "title",
] as const;

const ARITY: Record<string, readonly [number, number]> = {
  if: [3, 3],
  empty: [1, 1],
  abs: [1, 1],
  round: [1, 2],
  floor: [1, 1],
  ceil: [1, 1],
  sqrt: [1, 1],
  min: [1, 50],
  max: [1, 50],
  toNumber: [1, 1],
  length: [1, 1],
  upper: [1, 1],
  lower: [1, 1],
  trim: [1, 1],
  contains: [2, 2],
  replace: [3, 3],
  concat: [1, 50],
  slice: [2, 3],
  toText: [1, 1],
  today: [0, 0],
  now: [0, 0],
  date: [1, 1],
  dateAdd: [3, 3],
  dateBetween: [3, 3],
  year: [1, 1],
  month: [1, 1],
  day: [1, 1],
  title: [0, 0],
  trame: [0, 0],
};

const THREAD = "Tout tient à un fil. Surtout ce tableau.";

const RETURNS: Record<string, FormulaType> = {
  empty: "boolean",
  contains: "boolean",
  length: "number",
  toNumber: "number",
  year: "number",
  month: "number",
  day: "number",
  dateBetween: "number",
  abs: "number",
  round: "number",
  floor: "number",
  ceil: "number",
  sqrt: "number",
  min: "number",
  max: "number",
  upper: "text",
  lower: "text",
  trim: "text",
  replace: "text",
  concat: "text",
  slice: "text",
  toText: "text",
  title: "text",
  trame: "text",
  today: "date",
  now: "date",
  date: "date",
  dateAdd: "date",
};

function checkCall(name: string, count: number): void {
  // Names come from the formula: only the table's own keys, as on the server (#541).
  const arity = Object.hasOwn(ARITY, name) ? ARITY[name] : undefined;
  if (!arity) throw new FormulaError("function", name);
  if (count < arity[0] || count > arity[1]) throw new FormulaError("arguments", name);
}

/** Static type of a formula's result, given the types of the properties it reads. */
export function formulaType(node: Node, propType: (name: string) => FormulaType): FormulaType {
  switch (node.k) {
    case "lit":
      return typeof node.v === "number"
        ? "number"
        : typeof node.v === "string"
          ? "text"
          : "boolean";
    case "prop":
      return propType(node.name);
    case "not":
      return "boolean";
    case "neg":
      return "number";
    case "bin": {
      if (["and", "or", "==", "!=", "<", "<=", ">", ">="].includes(node.op)) return "boolean";
      if (node.op !== "+") return "number";
      const a = formulaType(node.a, propType);
      const b = formulaType(node.b, propType);
      if (a === "text" || b === "text") return "text";
      return a === "number" && b === "number" ? "number" : "any";
    }
    case "call": {
      if (node.name === "if") {
        const a = node.args[1] ? formulaType(node.args[1], propType) : "any";
        const b = node.args[2] ? formulaType(node.args[2], propType) : "any";
        return a === b ? a : "any";
      }
      return (Object.hasOwn(RETURNS, node.name) ? RETURNS[node.name] : undefined) ?? "any";
    }
  }
}

// --- Evaluation -------------------------------------------------------------------------

export interface FormulaContext {
  /** Value of the property with this name (case-insensitive); throws "property" if none. */
  prop(name: string): FormulaValue;
  /** Title of the page. */
  readonly title: string;
  /** Today (`YYYY-MM-DD`): the reader's day on screen, UTC on the server. */
  readonly today: string;
  /** The current minute (`YYYY-MM-DDTHH:MMZ`). */
  readonly now: string;
  /** Characters of text gone through so far by the formulas of the page. */
  readonly work?: { done: number };
}

const DAY_MS = 86_400_000;
const UNIT_MS: Record<string, number> = {
  minutes: 60_000,
  hours: 3_600_000,
  days: DAY_MS,
  weeks: 7 * DAY_MS,
};
const DATE = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})Z)?$/;

function isDate(value: FormulaValue): value is FormulaDate {
  return typeof value === "object" && value !== null;
}

function describe(value: FormulaValue): string {
  if (value === null) return "empty";
  if (isDate(value)) return "date";
  return typeof value === "boolean" ? "boolean" : typeof value === "number" ? "number" : "text";
}

function num(value: FormulaValue): number | null {
  if (value === null) return null;
  if (typeof value !== "number") throw new FormulaError("type", `number, not ${describe(value)}`);
  return value;
}

/** Characters of a text, as the server counts them (code points, not UTF-16 units). */
function chars(value: string): number {
  let count = 0;
  for (const _ of value) count += 1;
  return count;
}

function bounded(value: string): string {
  // A text of at most MAX_TEXT UTF-16 units has at most as many characters.
  if (value.length > MAX_TEXT && chars(value) > MAX_TEXT) throw new FormulaError("length");
  return value;
}

function text(value: FormulaValue): string {
  if (value === null) return "";
  if (typeof value !== "string") throw new FormulaError("type", `text, not ${describe(value)}`);
  return value;
}

function bool(value: FormulaValue): boolean {
  if (value === null) return false;
  if (typeof value !== "boolean") {
    throw new FormulaError("type", `true/false, not ${describe(value)}`);
  }
  return value;
}

function date(value: FormulaValue): FormulaDate | null {
  if (value === null) return null;
  if (!isDate(value)) throw new FormulaError("type", `date, not ${describe(value)}`);
  return value;
}

function finite(value: number): number {
  if (!Number.isFinite(value)) throw new FormulaError("number");
  return value === 0 ? 0 : value; // no -0
}

/** Milliseconds since 1970 of a date value, UTC. */
function epoch(value: FormulaDate): number {
  const m = DATE.exec(value.date);
  if (!m) throw new FormulaError("date", value.date);
  const [y, mo, d, h, mi] = m.slice(1).map((part) => Number(part ?? 0)) as number[];
  const ms = Date.UTC(y as number, (mo as number) - 1, d, h, mi);
  const back = new Date(ms);
  if (
    back.getUTCFullYear() !== y ||
    back.getUTCMonth() !== (mo as number) - 1 ||
    back.getUTCDate() !== d ||
    (h as number) > 23 ||
    (mi as number) > 59
  ) {
    throw new FormulaError("date", value.date);
  }
  return ms;
}

const pad = (n: number, width = 2) => String(n).padStart(width, "0");

function fromEpoch(ms: number, withTime: boolean): FormulaDate {
  const d = new Date(ms);
  const day = `${pad(d.getUTCFullYear(), 4)}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
  return { date: withTime ? `${day}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}Z` : day };
}

const hasTime = (value: FormulaDate) => value.date.includes("T");

function addMonths(value: FormulaDate, months: number): FormulaDate {
  const ms = epoch(value);
  const d = new Date(ms);
  const total = d.getUTCFullYear() * 12 + d.getUTCMonth() + months;
  const year = Math.floor(total / 12);
  const month = total - year * 12;
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const out = Date.UTC(
    year,
    month,
    Math.min(d.getUTCDate(), last),
    d.getUTCHours(),
    d.getUTCMinutes(),
  );
  return fromEpoch(out, hasTime(value));
}

function monthsBetween(a: FormulaDate, b: FormulaDate): number {
  const x = new Date(epoch(a));
  const y = new Date(epoch(b));
  let months = (x.getUTCFullYear() - y.getUTCFullYear()) * 12 + (x.getUTCMonth() - y.getUTCMonth());
  const rest = (d: Date) =>
    d.getUTCDate() * DAY_MS + d.getUTCHours() * 3_600_000 + d.getUTCMinutes() * 60_000;
  if (months > 0 && rest(x) < rest(y)) months -= 1;
  else if (months < 0 && rest(x) > rest(y)) months += 1;
  return months;
}

/** Text of a number, as JavaScript writes it (the server does the same). */
export function numberText(value: number): string {
  return String(value);
}

/** A value as text: what `toText` and `+` with a text give. */
export function formulaText(value: FormulaValue): string {
  if (value === null) return "";
  if (isDate(value)) return value.date;
  if (typeof value === "number") return numberText(value);
  return typeof value === "boolean" ? String(value) : value;
}

function compare(op: string, a: FormulaValue, b: FormulaValue): boolean {
  if (op === "==" || op === "!=") {
    const same =
      a === null || b === null ? a === b : isDate(a) && isDate(b) ? epoch(a) === epoch(b) : a === b;
    return op === "==" ? same : !same;
  }
  if (a === null || b === null) return false;
  let x: number | string;
  let y: number | string;
  if (isDate(a) && isDate(b)) {
    x = epoch(a);
    y = epoch(b);
  } else if (typeof a === "number" && typeof b === "number") {
    x = a;
    y = b;
  } else if (typeof a === "string" && typeof b === "string") {
    x = a;
    y = b;
  } else {
    throw new FormulaError("type", `${describe(a)} and ${describe(b)} cannot be compared`);
  }
  switch (op) {
    case "<":
      return x < y;
    case "<=":
      return x <= y;
    case ">":
      return x > y;
    default:
      return x >= y;
  }
}

function arithmetic(op: string, a: FormulaValue, b: FormulaValue): FormulaValue {
  if (op === "+" && (typeof a === "string" || typeof b === "string")) {
    if (isDate(a) || isDate(b)) throw new FormulaError("type", "date in +");
    return bounded(formulaText(a) + formulaText(b));
  }
  const x = num(a);
  const y = num(b);
  if (x === null || y === null) return null;
  switch (op) {
    case "+":
      return finite(x + y);
    case "-":
      return finite(x - y);
    case "*":
      return finite(x * y);
    case "/":
      if (y === 0) throw new FormulaError("division");
      return finite(x / y);
    case "%":
      if (y === 0) throw new FormulaError("division");
      return finite(x % y);
    default:
      return finite(x ** y);
  }
}

function unit(value: FormulaValue): string {
  const name = text(value);
  if (!Object.hasOwn(UNIT_MS, name) && name !== "months" && name !== "years") {
    throw new FormulaError("unit", name);
  }
  return name;
}

function evaluate(node: Node, ctx: FormulaContext): FormulaValue {
  spend([], ctx);
  switch (node.k) {
    case "lit":
      return node.v;
    case "prop": {
      const found = ctx.prop(node.name);
      spend([found], ctx);
      return found;
    }
    case "not":
      return !bool(evaluate(node.a, ctx));
    case "neg": {
      const x = num(evaluate(node.a, ctx));
      return x === null ? null : finite(-x);
    }
    case "bin": {
      if (node.op === "and") return bool(evaluate(node.a, ctx)) && bool(evaluate(node.b, ctx));
      if (node.op === "or") return bool(evaluate(node.a, ctx)) || bool(evaluate(node.b, ctx));
      const a = evaluate(node.a, ctx);
      const b = evaluate(node.b, ctx);
      spend([a, b], ctx);
      if (["==", "!=", "<", "<=", ">", ">="].includes(node.op)) return compare(node.op, a, b);
      return arithmetic(node.op, a, b);
    }
    case "call":
      return call(node, ctx);
  }
}

function call(node: Extract<Node, { k: "call" }>, ctx: FormulaContext): FormulaValue {
  checkCall(node.name, node.args.length);
  if (node.name === "if") {
    const [c, a, b] = node.args as [Node, Node, Node];
    return bool(evaluate(c, ctx)) ? evaluate(a, ctx) : evaluate(b, ctx);
  }
  const apply = FUNCTIONS.get(node.name);
  if (apply === undefined) throw new FormulaError("function", node.name);
  const args = node.args.map((arg) => evaluate(arg, ctx));
  spend(args, ctx);
  return apply(args, ctx);
}

/** A function of the formulas: its evaluated arguments, as many as given (#566). */
type FormulaFunction = (args: FormulaValue[], ctx: FormulaContext) => FormulaValue;

/** An optional argument: null when absent. */
const arg = (args: FormulaValue[], index: number): FormulaValue => args[index] ?? null;

function numberFunction(apply: (x: number) => number, negative = true): FormulaFunction {
  return (args) => {
    const x = num(arg(args, 0));
    if (x === null) return null;
    if (!negative && x < 0) throw new FormulaError("number");
    return finite(apply(x));
  };
}

function extreme(pick: (...values: number[]) => number): FormulaFunction {
  return (args) => {
    const numbers = args.map(num).filter((x): x is number => x !== null);
    return numbers.length === 0 ? null : pick(...numbers);
  };
}

function datePart(part: (at: Date) => number): FormulaFunction {
  return (args) => {
    const d = date(arg(args, 0));
    return d === null ? null : part(new Date(epoch(d)));
  };
}

const FUNCTIONS = new Map<string, FormulaFunction>([
  // Values
  ["empty", ([a = null]) => a === null || a === ""],
  [
    "toNumber",
    ([a = null]) => {
      if (a === null || typeof a === "number") return a;
      if (typeof a === "boolean") return a ? 1 : 0;
      const raw = text(a).trim().replace(",", ".");
      if (!/^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/.test(raw)) return null;
      const x = Number(raw);
      return Number.isFinite(x) ? x : null;
    },
  ],
  ["toText", ([a = null]) => formulaText(a)],
  // Numbers
  ["abs", numberFunction(Math.abs)],
  ["floor", numberFunction(Math.floor)],
  ["ceil", numberFunction(Math.ceil)],
  ["sqrt", numberFunction(Math.sqrt, false)],
  [
    "round",
    ([a = null, b = null]) => {
      const x = num(a);
      if (x === null) return null;
      const digits = b === null ? 0 : Math.trunc(num(b) as number);
      const scale = 10 ** digits;
      return finite(Math.floor(x * scale + 0.5) / scale);
    },
  ],
  ["min", extreme(Math.min)],
  ["max", extreme(Math.max)],
  // Texts
  ["length", ([a = null]) => [...text(a)].length],
  ["upper", ([a = null]) => text(a).toUpperCase()],
  ["lower", ([a = null]) => text(a).toLowerCase()],
  ["trim", ([a = null]) => text(a).trim()],
  ["contains", ([a = null, b = null]) => text(a).includes(text(b))],
  [
    "replace",
    ([a = null, b = null, c = null]) => {
      const search = text(b);
      if (search === "") return text(a);
      const parts = text(a).split(search);
      const size = chars(text(a)) + (parts.length - 1) * (chars(text(c)) - chars(search));
      if (size > MAX_TEXT) throw new FormulaError("length");
      return parts.join(text(c));
    },
  ],
  ["concat", (args) => bounded(args.map(formulaText).join(""))],
  [
    "slice",
    ([a = null, b = null, c = null]) => {
      const letters = [...text(a)];
      const start = num(b);
      const end = c === null ? letters.length : num(c);
      if (start === null || end === null) return null;
      return letters.slice(Math.trunc(start), Math.trunc(end)).join("");
    },
  ],
  // The page
  ["title", (_args, ctx) => ctx.title],
  ["trame", () => THREAD],
  // Dates
  ["today", (_args, ctx) => ({ date: ctx.today })],
  ["now", (_args, ctx) => ({ date: ctx.now })],
  [
    "date",
    ([a = null]) => {
      if (a === null) return null;
      if (isDate(a)) return a;
      const value = { date: text(a).trim() };
      epoch(value);
      return value;
    },
  ],
  [
    "dateAdd",
    ([a = null, b = null, c = null]) => {
      const d = date(a);
      const n = num(b);
      const u = unit(c);
      if (d === null || n === null) return null;
      const count = Math.trunc(n);
      if (u === "months" || u === "years") return addMonths(d, u === "years" ? count * 12 : count);
      const withTime = hasTime(d) || u === "minutes" || u === "hours";
      return fromEpoch(finite(epoch(d) + count * (UNIT_MS[u] as number)), withTime);
    },
  ],
  [
    "dateBetween",
    ([a = null, b = null, c = null]) => {
      const x = date(a);
      const y = date(b);
      const u = unit(c);
      if (x === null || y === null) return null;
      if (u === "months") return monthsBetween(x, y);
      if (u === "years") return Math.trunc(monthsBetween(x, y) / 12);
      return Math.trunc((epoch(x) - epoch(y)) / (UNIT_MS[u] as number));
    },
  ],
  ["year", datePart((at) => at.getUTCFullYear())],
  ["month", datePart((at) => at.getUTCMonth() + 1)],
  ["day", datePart((at) => at.getUTCDate())],
]);

export type FormulaResult = { readonly value: FormulaValue } | { readonly error: FormulaError };

/** Counts one step of a page's formulas and the characters it reads (`MAX_WORK`). */
function spend(values: readonly FormulaValue[], ctx: FormulaContext): void {
  if (!ctx.work) return;
  ctx.work.done += STEP;
  for (const value of values) if (typeof value === "string") ctx.work.done += chars(value);
  if (ctx.work.done > MAX_WORK) throw new FormulaError("length");
}

/** The result of a formula for a page; errors are returned, not thrown. */
export function runFormula(source: string | Node, ctx: FormulaContext): FormulaResult {
  try {
    const node = typeof source === "string" ? parseFormula(source) : source;
    return { value: evaluate(node, ctx) };
  } catch (error) {
    if (error instanceof FormulaError) return { error };
    if (error instanceof RangeError) return { error: new FormulaError("syntax", "too deep") };
    throw error;
  }
}
