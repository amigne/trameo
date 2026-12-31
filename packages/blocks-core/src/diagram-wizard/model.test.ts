// @vitest-environment happy-dom
/** Diagrams of the wizard (#503): always valid for Mermaid, and read back as written. */
import mermaid from "mermaid";
import { describe, expect, it } from "vitest";
import { SAMPLE_DIAGRAM } from "../mermaid.tsx";
import {
  DIAGRAM_KINDS,
  type Diagram,
  type DiagramKind,
  emptyDiagram,
  escapeText,
  readDiagram,
  SHAPES,
  TASK_STATES,
  writeDiagram,
} from "./model.ts";

/** Texts that mean something to one of the grammars. */
const TEXTS = [
  `a "b" 'c' #d; <b>x</b> & \`e\` : f, g | h [i] {j} (k) \\ %%l -- n --> o ~p~ *q* _r_ $$x$$ @{z}`,
  "é 漢字 😀 👩‍💻 عربي",
  "end",
  "title x",
  "Section y",
  "participant",
  "subgraph a",
  "done",
  "crit, x",
  "2024",
  "2024-01-01, 3d",
  "1. one",
  "- one",
  "+ one",
  "# x",
  "loop",
  "call a",
  "click b",
  "note over x",
  "after n1",
  "default",
  "&amp;",
  "#quot;",
  "#35;",
  "https://a.b/c?d=e",
  "A->>B: x",
  ":::x",
  "style:#35;x",
  "classDef x fill:#f00;",
  "%%{init: {}}%%",
  "accTitle: x",
  "vert",
  "Create the page",
  "on 2024-01-01",
  "Endives, notes and links",
  ..."accDescr,activate,actor,alt,and,autonumber,axisFormat x,box,break,class,critical,date,dateFormat x,deactivate,destroy,details,displayMode,else,excludes x,gantt,href,includes x,inclusiveEndDates,link,links,mindmap,note,opt,option,over,par,participant x,pie,properties,rect,root,section,sequenceDiagram,showData,style,tickInterval 1day,timeline,title,today,todayMarker off,topAxis,until x,weekday monday,weekend friday".split(
    ",",
  ),
  "x".repeat(400),
];

/** A diagram of each kind whose texts are all `text`. */
function filled(kind: DiagramKind, text: string): Diagram {
  switch (kind) {
    case "flowchart":
      return {
        kind,
        direction: "TB",
        steps: SHAPES.map((shape, i) => ({ id: `n${i + 1}`, text, shape })),
        links: [
          { from: "n1", to: "n2", text, style: "arrow" },
          { from: "n2", to: "n3", text: "", style: "dotted" },
          { from: "n3", to: "n3", text, style: "thick" },
          { from: "n4", to: "n1", text, style: "line" },
        ],
      };
    case "sequence":
      return {
        kind,
        numbered: true,
        participants: [
          { id: "p1", name: text, person: false },
          { id: "p2", name: text, person: true },
        ],
        messages: [
          { from: "p1", to: "p2", text, reply: false },
          { from: "p2", to: "p2", text, reply: true },
        ],
      };
    case "gantt":
      return {
        kind,
        title: text,
        tasks: TASK_STATES.map((state) => ({
          name: text,
          section: text,
          start: "2027-05-01",
          end: state === "milestone" ? "" : "2027-05-04",
          state,
        })),
      };
    case "mindmap":
      return { kind, root: text, items: [0, 1, 2, 1, 0].map((depth) => ({ text, depth })) };
    case "timeline":
      return {
        kind,
        title: text,
        periods: [
          { name: text, events: [text, text] },
          { name: text, events: [] },
        ],
      };
    case "pie":
      return {
        kind,
        title: text,
        showValues: true,
        slices: [
          { label: text, value: "12.5" },
          { label: `${text} 2`, value: "3" },
        ],
      };
  }
}

describe.each(DIAGRAM_KINDS)("%s", (kind) => {
  it("is valid and read back as written, whatever its texts", async () => {
    for (const text of TEXTS) {
      const diagram = filled(kind, text);
      const source = writeDiagram(diagram);
      if (source === null) throw new Error(`nothing written for ${text}`);
      await expect(mermaid.parse(source), source).resolves.toBeTruthy();
      expect(readDiagram(source), source).toEqual(diagram);
    }
  });

  it("holds nothing to draw while it is empty", () => {
    expect(writeDiagram(emptyDiagram(kind))).toBeNull();
  });

  it("is not read back with a line the wizard does not know", () => {
    const source = writeDiagram(filled(kind, "x"));
    expect(readDiagram(`${source}\n  %% a comment`)).toBeNull();
    expect(readDiagram(`${source}\n  accTitle: x`)).toBeNull();
    expect(readDiagram(`---\ntitle: x\n---\n${source}`)).toBeNull();
  });
});

describe("escapeText", () => {
  it("leaves ordinary texts as they are", () => {
    expect(escapeText("Réserver l'hôtel (3 nuits), 120.50")).toBe(
      "Réserver l'hôtel (3 nuits), 120.50",
    );
    expect(escapeText(" two\n lines ")).toBe("two lines");
    expect(escapeText("Endives")).toBe("Endives");
    expect(escapeText("End")).toBe("#69;nd");
    expect(escapeText('"x"')).toBe("#34;x#34;");
  });
});

describe("writeDiagram", () => {
  it("leaves out the lines not filled in", () => {
    const flow = emptyDiagram("flowchart");
    if (flow.kind !== "flowchart") return;
    flow.steps[0] = { id: "n1", text: "Start", shape: "round" };
    expect(writeDiagram(flow)).toBe('flowchart LR\n  n1("Start")');
  });

  it("gives a task without an end one day, and reads decimals with a comma", () => {
    const task = { section: "", start: "2027-05-01", end: "", state: "planned" } as const;
    expect(
      writeDiagram({ kind: "gantt", title: "", tasks: [{ ...task, name: "Book" }] }),
    ).toContain("Book :2027-05-01, 2027-05-01");
    expect(
      writeDiagram({
        kind: "pie",
        title: "",
        showValues: false,
        slices: [
          { label: "a", value: "1,5" },
          { label: "b", value: "-2" },
          { label: "c", value: "0.0000001" },
        ],
      }),
    ).toBe('pie\n  "a" : 1.5\n  "c" : 0.0000001');
  });

  it("never skips a level of a mind map", () => {
    const items = [
      { text: "a", depth: 3 },
      { text: "", depth: 0 },
      { text: "b", depth: 2 },
    ];
    expect(writeDiagram({ kind: "mindmap", root: "r", items })).toBe(
      'mindmap\n  root(("r"))\n    n1["a"]\n      n2["b"]',
    );
  });
});

describe("readDiagram", () => {
  it("reads what people usually write by hand", () => {
    expect(readDiagram(SAMPLE_DIAGRAM)).toEqual({
      kind: "flowchart",
      direction: "LR",
      steps: [
        { id: "A", text: "Idea", shape: "box" },
        { id: "B", text: "Draft", shape: "box" },
        { id: "C", text: "Page", shape: "box" },
      ],
      links: [
        { from: "A", to: "B", text: "", style: "arrow" },
        { from: "B", to: "C", text: "", style: "arrow" },
      ],
    });
    expect(readDiagram("graph TD;\n  A-->B{Sure?};\n  B-->|yes|C;")).toMatchObject({
      direction: "TB",
      steps: [{ id: "A", text: "A" }, { text: "Sure?", shape: "decision" }, { id: "C" }],
      links: [{ to: "B" }, { text: "yes", to: "C" }],
    });
    expect(readDiagram("sequenceDiagram\n  Ana->>Bruno: Hello\n  Bruno-->>Ana: Hi")).toMatchObject({
      participants: [{ name: "Ana" }, { name: "Bruno" }],
      messages: [{ reply: false }, { reply: true }],
    });
    expect(readDiagram('pie title Pets\n  "Dogs" : 3')).toMatchObject({ title: "Pets" });
    expect(readDiagram("timeline\n  2002 : LinkedIn\n       : Other")).toMatchObject({
      periods: [{ name: "2002", events: ["LinkedIn", "Other"] }],
    });
  });

  it("refuses what it would change", () => {
    for (const source of [
      "",
      "flowchart LR",
      "flowchart LR\n  A --> B\n  subgraph x\n  end",
      "flowchart LR\n  A[a<br>b]",
      'flowchart LR\n  A["`**x**`"]',
      "flowchart LR\n  A[#hearts;]",
      "flowchart LR\n  A & B --> C",
      "flowchart LR\n  A -- text --> B",
      "flowchart LR\n  A[/x/]",
      "classDiagram\n  A <|-- B",
      "sequenceDiagram\n  A->>B: x\n  Note over A: y",
      "sequenceDiagram\n  A->>+B: x",
      "gantt\n  dateFormat YYYY-MM-DD\n  Task :2027-05-01, 3d",
      "gantt\n  dateFormat YYYY-MM-DD\n  Task :2027-05-01, 2027-05-03",
      "mindmap\n  root(x)",
      "mindmap\n  root((x))\n    plain",
      "timeline\n  section x\n  2002 : y",
      'pie\n  "a" : 0',
    ]) {
      expect(readDiagram(source), source).toBeNull();
    }
  });
});
