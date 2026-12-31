/**
 * Diagrams made by the wizard (#503): what the person fills in, the Mermaid source written
 * from it, and the way back.
 *
 * - A text is escaped wherever Mermaid could read it as something else (`escapeText`), so the
 *   source is valid whatever is typed.
 * - `readDiagram` only accepts a source it understands down to its last line: writing it back
 *   never loses anything. Any other source is edited by hand.
 */

export const DIAGRAM_KINDS = [
  "flowchart",
  "sequence",
  "gantt",
  "mindmap",
  "timeline",
  "pie",
] as const;
export type DiagramKind = (typeof DIAGRAM_KINDS)[number];

export const DIRECTIONS = ["LR", "TB", "RL", "BT"] as const;
export const SHAPES = ["box", "round", "pill", "decision", "circle", "database"] as const;
export const LINKS = ["arrow", "line", "dotted", "thick"] as const;
export const TASK_STATES = ["planned", "active", "done", "critical", "milestone"] as const;

export type Direction = (typeof DIRECTIONS)[number];
export type Shape = (typeof SHAPES)[number];
export type LinkStyle = (typeof LINKS)[number];
export type TaskState = (typeof TASK_STATES)[number];

export interface FlowStep {
  id: string;
  text: string;
  shape: Shape;
}
export interface FlowLink {
  from: string;
  to: string;
  text: string;
  style: LinkStyle;
}
export interface Flowchart {
  kind: "flowchart";
  direction: Direction;
  steps: FlowStep[];
  links: FlowLink[];
}

export interface Participant {
  id: string;
  name: string;
  /** Drawn as a person rather than a box. */
  person: boolean;
}
export interface Message {
  from: string;
  to: string;
  text: string;
  /** A dotted arrow. */
  reply: boolean;
}
export interface Sequence {
  kind: "sequence";
  numbered: boolean;
  participants: Participant[];
  messages: Message[];
}

export interface Task {
  name: string;
  section: string;
  /** Days, `YYYY-MM-DD`; the last one included. */
  start: string;
  end: string;
  state: TaskState;
}
export interface Gantt {
  kind: "gantt";
  title: string;
  tasks: Task[];
}

export interface MindItem {
  text: string;
  /** 0: right under the central idea. */
  depth: number;
}
export interface Mindmap {
  kind: "mindmap";
  root: string;
  items: MindItem[];
}

export interface Period {
  name: string;
  events: string[];
}
export interface Timeline {
  kind: "timeline";
  title: string;
  periods: Period[];
}

export interface Slice {
  label: string;
  /** As typed. */
  value: string;
}
export interface Pie {
  kind: "pie";
  title: string;
  showValues: boolean;
  slices: Slice[];
}

export type Diagram = Flowchart | Sequence | Gantt | Mindmap | Timeline | Pie;

// --- Texts --------------------------------------------------------------------

/** Characters no Mermaid grammar gives a meaning to. The others are written as entities. */
const RISKY = /[^\p{L}\p{N}\p{M}\p{Extended_Pictographic} ,.!?'()/+-]/gu;
/**
 * Starts of a line that mean something in the diagrams whose texts are not quoted: a word of
 * the grammar, a date.
 */
const STATEMENT =
  /^(?:\d{4}-\d|(?:accDescr|accTitle|activate|actor|after|alt|and|autonumber|axisFormat|box|break|call|class|click|create|critical|date|dateFormat|deactivate|destroy|details|displayMode|else|end|excludes|gantt|href|includes|inclusiveEndDates|link|links|loop|note|opt|option|over|par|par_over|participant|properties|rect|section|sequenceDiagram|style|tickInterval|timeline|title|today|todayMarker|topAxis|until|vert|weekday|weekend)(?![\p{L}\p{N}_]))/iu;

const entity = (char: string) => `#${char.codePointAt(0)};`;

/** A text on one line, without surrounding spaces. */
export function tidy(text: string): string {
  return text
    .replace(/\p{Cs}/gu, "\ufffd")
    .replace(/[\s\p{Cc}]+/gu, " ")
    .trim();
}

/** A text between quotes. */
export function quotedText(text: string): string {
  return tidy(text).replace(RISKY, entity);
}

/** A text without quotes: its first character too, when it would be read as a statement. */
export function escapeText(text: string): string {
  const escaped = quotedText(text);
  if (
    escaped === "" ||
    (/^[\p{L}\p{N}\p{Extended_Pictographic}#]/u.test(escaped) && !STATEMENT.test(escaped))
  )
    return escaped;
  return escaped.replace(/^./u, entity);
}

const NAMED: Readonly<Record<string, string>> = { quot: '"', amp: "&", lt: "<", gt: ">" };

/** The text behind the entities, or null for one the wizard cannot show as typed. */
function unescapeText(text: string): string | null {
  let known = true;
  const read = text.replace(/#(\w+);/g, (_, name: string) => {
    const code = /^\d+$/.test(name) ? Number(name) : null;
    if (code !== null && code >= 32 && code <= 0x10ffff) return String.fromCodePoint(code);
    if (Object.hasOwn(NAMED, name)) return NAMED[name] as string;
    known = false;
    return "";
  });
  // HTML and Markdown in a text would be shown as typed once written back.
  return known && !/<[a-z/!]|`/i.test(text) ? read.trim() : null;
}

// --- New diagrams -------------------------------------------------------------

/** An identifier of the form `<prefix>1` that none of `used` has. */
export function freeId(prefix: string, used: readonly { id: string }[]): string {
  const ids = new Set(used.map((item) => item.id));
  let n = used.length + 1;
  while (ids.has(`${prefix}${n}`)) n++;
  return `${prefix}${n}`;
}

export function emptyDiagram(kind: DiagramKind): Diagram {
  switch (kind) {
    case "flowchart":
      return {
        kind,
        direction: "LR",
        steps: [
          { id: "n1", text: "", shape: "box" },
          { id: "n2", text: "", shape: "box" },
        ],
        links: [{ from: "n1", to: "n2", text: "", style: "arrow" }],
      };
    case "sequence":
      return {
        kind,
        numbered: false,
        participants: [
          { id: "p1", name: "", person: false },
          { id: "p2", name: "", person: false },
        ],
        messages: [{ from: "p1", to: "p2", text: "", reply: false }],
      };
    case "gantt":
      return {
        kind,
        title: "",
        tasks: [{ name: "", section: "", start: "", end: "", state: "planned" }],
      };
    case "mindmap":
      return { kind, root: "", items: [{ text: "", depth: 0 }] };
    case "timeline":
      return { kind, title: "", periods: [{ name: "", events: [""] }] };
    case "pie":
      return {
        kind,
        title: "",
        showValues: false,
        slices: [
          { label: "", value: "" },
          { label: "", value: "" },
        ],
      };
  }
}

// --- To Mermaid ---------------------------------------------------------------

const SHAPE_MARKS: Readonly<Record<Shape, readonly [string, string]>> = {
  box: ["[", "]"],
  round: ["(", ")"],
  pill: ["([", "])"],
  decision: ["{", "}"],
  circle: ["((", "))"],
  database: ["[(", ")]"],
};
const LINK_MARKS: Readonly<Record<LinkStyle, string>> = {
  arrow: "-->",
  line: "---",
  dotted: "-.->",
  thick: "==>",
};
const STATE_MARKS: Readonly<Record<TaskState, string>> = {
  planned: "",
  active: "active, ",
  done: "done, ",
  critical: "crit, ",
  milestone: "milestone, ",
};

export function isDay(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

/** The value of a slice, with a decimal point or comma, or null. */
export function sliceValue(value: string): number | null {
  const text = value.trim().replace(",", ".");
  if (!/^\d+(\.\d+)?$/.test(text)) return null;
  const number = Number(text);
  return number > 0 && number < 1e15 ? number : null;
}

/** Depths that never skip a level: each item is at most one level under the one above it. */
export function levelled(items: readonly MindItem[]): MindItem[] {
  let above = -1;
  return items.map((item) => {
    above = Math.max(0, Math.min(item.depth, above + 1));
    return { ...item, depth: above };
  });
}

/**
 * The source of a diagram, or null while it holds nothing to draw. Lines not filled in yet
 * are left out.
 */
export function writeDiagram(diagram: Diagram): string | null {
  switch (diagram.kind) {
    case "flowchart": {
      const steps = diagram.steps.filter((step) => tidy(step.text) !== "");
      if (steps.length === 0) return null;
      const ids = new Set(steps.map((step) => step.id));
      const lines = steps.map((step) => {
        const [open, close] = SHAPE_MARKS[step.shape];
        return `${step.id}${open}"${quotedText(step.text)}"${close}`;
      });
      for (const link of diagram.links) {
        if (!ids.has(link.from) || !ids.has(link.to)) continue;
        const text = quotedText(link.text);
        lines.push(
          `${link.from} ${LINK_MARKS[link.style]}${text === "" ? "" : `|"${text}"|`} ${link.to}`,
        );
      }
      return source(`flowchart ${diagram.direction}`, lines);
    }
    case "sequence": {
      const participants = diagram.participants.filter((one) => tidy(one.name) !== "");
      if (participants.length === 0) return null;
      const ids = new Set(participants.map((one) => one.id));
      const lines = diagram.numbered ? ["autonumber"] : [];
      for (const one of participants) {
        lines.push(`${one.person ? "actor" : "participant"} ${one.id} as ${escapeText(one.name)}`);
      }
      for (const { from, to, text, reply } of diagram.messages) {
        if (!ids.has(from) || !ids.has(to) || tidy(text) === "") continue;
        lines.push(`${from}${reply ? "-->>" : "->>"}${to}: ${escapeText(text)}`);
      }
      return source("sequenceDiagram", lines);
    }
    case "gantt": {
      const tasks = diagram.tasks.filter((task) => tidy(task.name) !== "" && isDay(task.start));
      if (tasks.length === 0) return null;
      const lines = titled(diagram.title);
      lines.push("dateFormat YYYY-MM-DD", "inclusiveEndDates");
      let section = "";
      for (const task of tasks) {
        const named = escapeText(task.section);
        if (named !== "" && named !== section) lines.push(`section ${named}`);
        if (named !== "") section = named;
        const end = isDay(task.end) && task.end > task.start ? task.end : task.start;
        const span = task.state === "milestone" ? "0d" : end;
        lines.push(`${escapeText(task.name)} :${STATE_MARKS[task.state]}${task.start}, ${span}`);
      }
      return source("gantt", lines);
    }
    case "mindmap": {
      if (tidy(diagram.root) === "") return null;
      const items = levelled(diagram.items.filter((item) => tidy(item.text) !== ""));
      const lines = [`root(("${quotedText(diagram.root)}"))`];
      items.forEach((item, index) => {
        lines.push(`${"  ".repeat(item.depth + 1)}n${index + 1}["${quotedText(item.text)}"]`);
      });
      return source("mindmap", lines);
    }
    case "timeline": {
      const periods = diagram.periods.filter((period) => tidy(period.name) !== "");
      if (periods.length === 0) return null;
      const lines = titled(diagram.title);
      for (const period of periods) {
        const events = period.events.map(escapeText).filter((event) => event !== "");
        lines.push([escapeText(period.name), ...events].join(" : "));
      }
      return source("timeline", lines);
    }
    case "pie": {
      const lines = titled(diagram.title);
      const before = lines.length;
      for (const slice of diagram.slices) {
        const value = sliceValue(slice.value);
        if (tidy(slice.label) === "" || value === null) continue;
        lines.push(`"${quotedText(slice.label)}" : ${plain(value)}`);
      }
      if (lines.length === before) return null;
      return source(diagram.showValues ? "pie showData" : "pie", lines);
    }
  }
}

function source(head: string, lines: readonly string[]): string {
  return [head, ...lines.map((line) => `  ${line}`)].join("\n");
}

function titled(title: string): string[] {
  const text = escapeText(title);
  return text === "" ? [] : [`title ${text}`];
}

/** A number without an exponent. */
function plain(value: number): string {
  const text = String(value);
  return text.includes("e") ? value.toFixed(20).replace(/0+$/, "") : text;
}

// --- From Mermaid -------------------------------------------------------------

/** The diagram of a source, or null when the wizard cannot show all of it. */
export function readDiagram(text: string): Diagram | null {
  const [head = "", ...rest] = text.split(/\r\n?|\n/).filter((line) => line.trim() !== "");
  const words = head.trim().replace(/;$/, "");
  let match = /^(?:flowchart|graph)(?:\s+(TB|TD|BT|LR|RL))?$/.exec(words);
  if (match) {
    const direction = match[1] === undefined || match[1] === "TD" ? "TB" : match[1];
    return readFlowchart(direction as Direction, rest);
  }
  if (words === "sequenceDiagram") return readSequence(rest);
  if (words === "gantt") return readGantt(rest);
  if (words === "mindmap") return readMindmap(rest);
  if (words === "timeline") return readTimeline(rest);
  match = /^pie(\s+showData)?(?:\s+title\s+(\S.*))?$/.exec(words);
  if (match) return readPie(match[1] !== undefined, match[2], rest);
  return null;
}

const ID = "[A-Za-z][A-Za-z0-9_]*";
/** What a text between the marks of a step may hold without quotes. */
const BARE = '[^"[\\](){}<>|`\\\\/]+';
const STEP = new RegExp(
  `^(${ID})(?:(\\(\\[|\\[\\(|\\(\\(|\\[|\\(|\\{)(?:"([^"\`]*)"|(${BARE}))(\\]\\)|\\)\\]|\\)\\)|\\]|\\)|\\}))?`,
);
const LINK = new RegExp(`^\\s*(-->|---|-\\.->|==>)(?:\\s*\\|(?:"([^"\`]*)"|(${BARE}))\\|)?\\s*`);
/** Words that are statements of a flowchart, not steps. */
const NOT_STEPS = new Set([
  "subgraph",
  "end",
  "style",
  "linkStyle",
  "classDef",
  "class",
  "click",
  "direction",
  "default",
  "graph",
  "flowchart",
]);

function readFlowchart(direction: Direction, lines: readonly string[]): Flowchart | null {
  const steps = new Map<string, FlowStep>();
  const links: FlowLink[] = [];
  const shapes = Object.entries(SHAPE_MARKS) as [Shape, readonly [string, string]][];

  /** Reads one step at the start of `text`: its identifier and what follows. */
  const step = (text: string): [string, string] | null => {
    const found = STEP.exec(text);
    if (!found) return null;
    const [all, id = "", open, quoted, bare, close] = found;
    if (NOT_STEPS.has(id)) return null;
    if (open !== undefined) {
      const shape = shapes.find(([, marks]) => marks[0] === open && marks[1] === close);
      const label = unescapeText(quoted ?? bare ?? "");
      if (!shape || label === null || label === "") return null;
      steps.set(id, { id, text: label, shape: shape[0] });
    } else if (!steps.has(id)) {
      steps.set(id, { id, text: id, shape: "box" });
    }
    return [id, text.slice(all.length)];
  };

  for (const line of lines) {
    let left = line.trim().replace(/;$/, "");
    let from = step(left);
    if (!from) return null;
    left = from[1];
    while (left.trim() !== "") {
      const link = LINK.exec(left);
      if (!link) return null;
      const to = step(left.slice(link[0].length));
      const text = unescapeText(link[2] ?? link[3] ?? "");
      if (!to || text === null) return null;
      const style = LINKS.find((one) => LINK_MARKS[one] === link[1]) as LinkStyle;
      links.push({ from: from[0], to: to[0], text, style });
      from = to;
      left = to[1];
    }
  }
  return steps.size === 0
    ? null
    : { kind: "flowchart", direction, steps: [...steps.values()], links };
}

const DECLARED = new RegExp(`^(participant|actor)\\s+(${ID})(?:\\s+as\\s+(.+))?$`);
const SAID = new RegExp(`^(${ID})\\s*(-->>|->>)\\s*(${ID})\\s*:\\s*(.+)$`);

function readSequence(lines: readonly string[]): Sequence | null {
  const participants: Participant[] = [];
  const messages: Message[] = [];
  let numbered = false;
  const known = (id: string) => {
    if (!participants.some((one) => one.id === id)) {
      participants.push({ id, name: id, person: false });
    }
  };
  for (const [index, raw] of lines.entries()) {
    const line = raw.trim();
    if (line === "autonumber" && index === 0) {
      numbered = true;
      continue;
    }
    const declared = DECLARED.exec(line);
    if (declared) {
      const [, what, id = "", alias] = declared;
      const name = freeText(alias ?? id);
      if (name === null || participants.some((one) => one.id === id)) return null;
      participants.push({ id, name, person: what === "actor" });
      continue;
    }
    const said = SAID.exec(line);
    if (!said) return null;
    const [, from = "", arrow, to = "", content = ""] = said;
    const text = freeText(content);
    if (text === null) return null;
    known(from);
    known(to);
    messages.push({ from, to, text, reply: arrow === "-->>" });
  }
  return participants.length === 0 ? null : { kind: "sequence", numbered, participants, messages };
}

/** A text that is not between quotes: `;` and `#` outside an entity end it. */
function freeText(text: string): string | null {
  const plainText = text.replace(/#\w+;/g, "");
  return /[;#]|%%/.test(plainText) ? null : unescapeText(text) || null;
}

const TASK =
  /^([^:]+?)\s*:\s*(?:(active|done|crit|milestone)\s*,\s*)?(\d{4}-\d{2}-\d{2})\s*,\s*(\d{4}-\d{2}-\d{2}|0d)$/;

function readGantt(lines: readonly string[]): Gantt | null {
  let title = "";
  let section = "";
  let inclusive = false;
  const tasks: Task[] = [];
  for (const raw of lines) {
    const line = raw.trim();
    if (/^dateFormat\s+YYYY-MM-DD$/.test(line)) continue;
    if (line === "inclusiveEndDates") {
      inclusive = true;
      continue;
    }
    const named = /^(title|section)\s+(.+)$/.exec(line);
    if (named) {
      const text = freeText(named[2] ?? "");
      if (text === null || (named[1] === "title" && title !== "")) return null;
      if (named[1] === "title") title = text;
      else section = text;
      continue;
    }
    const [all, label = "", mark, start = "", end = ""] = TASK.exec(line) ?? [];
    // Without `inclusiveEndDates`, the last day of a task is the one before its end.
    if (all === undefined || !inclusive || STATEMENT.test(label)) return null;
    const name = freeText(label);
    const milestone = mark === "milestone";
    if (name === null || !isDay(start) || milestone !== (end === "0d")) return null;
    if (!milestone && (!isDay(end) || end < start)) return null;
    const state = TASK_STATES.find((one) => STATE_MARKS[one] === (mark ? `${mark}, ` : ""));
    tasks.push({ name, section, start, end: milestone ? "" : end, state: state ?? "planned" });
  }
  return tasks.length === 0 ? null : { kind: "gantt", title, tasks };
}

const IDEA = new RegExp(`^(\\s*)(?:${ID})?(\\(\\(|\\[)(?:"([^"\`]*)"|(${BARE}))(\\)\\)|\\])$`);

function readMindmap(lines: readonly string[]): Mindmap | null {
  let root: string | null = null;
  const items: MindItem[] = [];
  // Indentation of the items above, the central idea first.
  const above: number[] = [];
  for (const line of lines) {
    const found = IDEA.exec(line.trimEnd().replaceAll("\t", "    "));
    if (!found) return null;
    const [, space = "", open, quoted, bare, close] = found;
    const text = unescapeText(quoted ?? bare ?? "");
    const central = root === null;
    // The central idea is a circle, the others are boxes: other shapes would be lost.
    if (!text || open !== (central ? "((" : "[") || close !== (central ? "))" : "]")) return null;
    if (central) {
      root = text;
      above.push(space.length);
      continue;
    }
    while (above.length > 0 && (above.at(-1) as number) >= space.length) above.pop();
    if (above.length === 0) return null;
    items.push({ text, depth: above.length - 1 });
    above.push(space.length);
  }
  return root === null ? null : { kind: "mindmap", root, items };
}

function readTimeline(lines: readonly string[]): Timeline | null {
  let title = "";
  const periods: Period[] = [];
  for (const raw of lines) {
    const line = raw.trim();
    const named = /^title\s+(.+)$/.exec(line);
    if (named) {
      const text = freeText(named[1] ?? "");
      if (text === null || title !== "" || periods.length > 0) return null;
      title = text;
      continue;
    }
    // Events on a line of their own belong to the period above.
    const more = line.startsWith(":");
    const parts = line.split(/(?:^|\s+):\s+/).map(freeText);
    if (more) parts.shift();
    if (parts.length === 0 || parts.includes(null)) return null;
    const texts = parts as string[];
    if (more) {
      const last = periods.at(-1);
      if (!last) return null;
      last.events.push(...texts);
      continue;
    }
    if (STATEMENT.test(line)) return null;
    const [name = "", ...events] = texts;
    periods.push({ name, events });
  }
  return periods.length === 0 ? null : { kind: "timeline", title, periods };
}

function readPie(
  showValues: boolean,
  inline: string | undefined,
  lines: readonly string[],
): Pie | null {
  let title = inline === undefined ? "" : freeText(inline);
  const slices: Slice[] = [];
  for (const raw of lines) {
    const line = raw.trim();
    const named = /^title\s+(.+)$/.exec(line);
    if (named) {
      if (title !== "") return null;
      title = freeText(named[1] ?? "");
      continue;
    }
    const slice = /^"([^"`]*)"\s*:\s*(\d+(?:\.\d+)?)$/.exec(line);
    const label = slice && unescapeText(slice[1] ?? "");
    if (!slice || !label || sliceValue(slice[2] ?? "") === null) return null;
    slices.push({ label, value: slice[2] ?? "" });
  }
  if (title === null || slices.length === 0) return null;
  return { kind: "pie", title, showValues, slices };
}
