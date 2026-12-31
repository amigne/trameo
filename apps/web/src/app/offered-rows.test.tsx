// @vitest-environment happy-dom
/** Rows offered by the `[[` search and by relations, by the setting of their database
 * (#1010) and the filters of the relation (#1011). */
import {
  createColumn,
  createDatabase,
  createPage,
  createRow,
  type PropertyRecord,
  type PropertyValue,
  readTree,
  setFormula,
  setPropertyValue,
  setRelationTarget,
  setRowsOffered,
  showReverse,
  type ViewFilter,
} from "@trameo/workspace";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";

const world = vi.hoisted(() => ({ root: null as unknown, docs: new Map<string, unknown>() }));
vi.mock("./workspace.tsx", async (original) => ({
  ...(await original<typeof import("./workspace.tsx")>()),
  useWorkspace: () => ({ tree: readTree(world.root as Y.Doc), doc: world.root, info: null }),
}));
vi.mock("./people.ts", () => ({ useMembers: () => ({ people: [], name: (id: string) => id }) }));
vi.mock("./sync.ts", async (original) => ({
  ...(await original<typeof import("./sync.ts")>()),
  useDocuments: (ids: readonly string[]) => ({
    docs: new Map([...world.docs].filter(([id]) => ids.includes(id))),
    version: 0,
  }),
}));

const { leftOutBy, useRowsNotOffered } = await import("./offered-rows.ts");
const { ValueEditor } = await import("./properties.tsx");
const { linkMatches } = await import("./search-results.ts");

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let clients = "";
let rows: Record<string, string> = {};
let active = "";
let root: Y.Doc;
let db: Y.Doc;
let mounted: Root | null = null;

beforeEach(() => {
  root = new Y.Doc();
  db = new Y.Doc();
  clients = createDatabase(root, { title: "Clients" });
  active = createColumn(db, "Active", "checkbox");
  rows = {};
  for (const title of ["Client A", "Client B", "Client C"])
    rows[title] = createRow(root, db, clients, { title });
  setPropertyValue(db, rows["Client A"] as string, active, true);
  createPage(root, { title: "Client meeting" });
  world.root = root;
  world.docs = new Map([[clients, db]]);
});

afterEach(() => {
  act(() => mounted?.unmount());
  mounted = null;
  document.body.innerHTML = "";
});

const onlyActive = (): ViewFilter[] => [{ property: active, op: "checked" }];

function render(node: React.ReactNode) {
  const host = document.createElement("div");
  document.body.append(host);
  mounted = createRoot(host);
  act(() => mounted?.render(node));
  return host;
}

let found: ReadonlySet<string> = new Set();
function Probe() {
  found = useRowsNotOffered()();
  return null;
}

function notOffered(): ReadonlySet<string> {
  render(<Probe />);
  act(() => mounted?.unmount());
  return found;
}

const search = (query: string, limit = 12) =>
  linkMatches(readTree(root), query, limit, null, notOffered()).map((m) => m.record.title);

/** What a relation offers once its list is open. */
function offered(
  relationTo: string | null,
  value: string[] = [],
  onChange = vi.fn(),
  relationFilters: ViewFilter[] = [],
) {
  const property = {
    id: "p",
    name: "Client",
    type: "relation",
    options: [],
    single: false,
    relationTo,
    relationFilters,
  } as unknown as PropertyRecord;
  const host = render(
    <ValueEditor
      doc={db}
      property={property}
      value={value as unknown as PropertyValue}
      editable
      onChange={onChange}
    />,
  );
  act(() => host.querySelector<HTMLButtonElement>("button[aria-label^='Client']")?.click());
  return [...document.querySelectorAll("[role=menuitemcheckbox] .truncate")].map(
    (e) => e.textContent,
  );
}

describe("the [[ search", () => {
  it("offers all the rows without a setting", () => {
    expect(search("client")).toEqual([
      "Client A",
      "Client B",
      "Client C",
      "Client meeting",
      "Clients",
    ]);
  });

  it("offers the rows that meet the filter, which leave their place to other pages", () => {
    setRowsOffered(root, clients, { none: false, filters: onlyActive() });
    expect(search("client")).toEqual(["Client A", "Client meeting", "Clients"]);
    expect(search("client", 3)).toHaveLength(3);
    expect(search("client b")).toEqual([]);
    setPropertyValue(db, rows["Client B"] as string, active, true);
    expect(search("client b")).toEqual(["Client B"]);
  });

  it("offers no row, but the database itself", () => {
    setRowsOffered(root, clients, { none: true, filters: onlyActive() });
    expect(search("client")).toEqual(["Client meeting", "Clients"]);
  });

  it("offers no row of a filtered database this device does not have yet", () => {
    setRowsOffered(root, clients, { none: false, filters: onlyActive() });
    world.docs = new Map();
    expect(search("client")).toEqual(["Client meeting", "Clients"]);
  });
});

describe("relations", () => {
  it("to any page follow the setting, to the database do not", () => {
    setRowsOffered(root, clients, { none: false, filters: onlyActive() });
    expect(offered(null)).toEqual(["Client A", "Client meeting", "Clients"]);
    act(() => mounted?.unmount());
    expect(offered(clients)).toEqual(["Client A", "Client B", "Client C"]);
    act(() => mounted?.unmount());
    setRowsOffered(root, clients, { none: true, filters: [] });
    expect(offered(null)).toEqual(["Client meeting", "Clients"]);
    act(() => mounted?.unmount());
    expect(offered(clients)).toEqual(["Client A", "Client B", "Client C"]);
  });

  it("keep showing a row no longer offered, which can be removed", () => {
    setRowsOffered(root, clients, { none: true, filters: [] });
    const onChange = vi.fn();
    expect(offered(null, [rows["Client B"] as string], onChange)).not.toContain("Client B");
    const remove = document.querySelector<HTMLButtonElement>("[aria-label='Remove Client B']");
    act(() => remove?.click());
    expect(onChange).toHaveBeenCalledWith(undefined);
  });
});

describe("relations with a filter (#1011)", () => {
  const status = () => document.querySelector("[role=status]")?.textContent ?? null;

  it("offer the rows that meet it, and say so", () => {
    expect(offered(clients, [], vi.fn(), onlyActive())).toEqual(["Client A"]);
    expect(status()).toBe("A filter limits the rows offered.");
    act(() => mounted?.unmount());
    // Whatever the database offers to the relations to any page.
    setRowsOffered(root, clients, { none: true, filters: [] });
    expect(offered(clients, [], vi.fn(), onlyActive())).toEqual(["Client A"]);
  });

  it("say nothing when every row meets it, and ignore a deleted column", () => {
    expect(offered(clients, [], vi.fn(), [{ property: "gone", op: "checked" }])).toHaveLength(3);
    expect(status()).toBeNull();
  });

  it("keep showing a chosen row left out, which can be removed", () => {
    const onChange = vi.fn();
    expect(offered(clients, [rows["Client B"] as string], onChange, onlyActive())).toEqual([
      "Client A",
    ]);
    const remove = document.querySelector<HTMLButtonElement>("[aria-label='Remove Client B']");
    act(() => remove?.click());
    expect(onChange).toHaveBeenCalledWith(undefined);
  });

  it("offer nothing until the database is on the device, and say why", () => {
    world.docs = new Map();
    expect(offered(clients, [], vi.fn(), onlyActive())).toEqual([]);
    expect(status()).toBe("The rows are offered once their database is on this device.");
  });
});

describe("filters on computed columns", () => {
  const left = (filters: ViewFilter[]) => {
    const reading = {
      tree: readTree(root),
      docs: world.docs as Map<string, Y.Doc>,
      names: (id: string) => id,
      titles: (id: string) => readTree(root).get(id)?.title ?? "",
    };
    const found = leftOutBy({ database: clients, filters }, reading);
    return Object.keys(rows).filter((title) => found.has(rows[title] as string));
  };

  it("read formulas and reverse relations", () => {
    const label = createColumn(db, "Label", "formula");
    setFormula(db, label, 'if(prop("Active"), "yes", "no")');
    expect(left([{ property: label, op: "is", value: "yes" }])).toEqual(["Client B", "Client C"]);

    const invoices = createDatabase(root, { title: "Invoices" });
    const invoicesDb = new Y.Doc();
    const client = createColumn(invoicesDb, "Client", "relation");
    setRelationTarget(invoicesDb, client, clients);
    const row = createRow(root, invoicesDb, invoices, { title: "F-1" });
    setPropertyValue(invoicesDb, row, client, [rows["Client C"] as string]);
    world.docs = new Map([
      [clients, db],
      [invoices, invoicesDb],
    ]);
    const reverse = showReverse(db, invoices, client, "Invoices");
    expect(left([{ property: reverse, op: "notEmpty" }])).toEqual(["Client A", "Client B"]);
  });

  it("stay quick with a large database", () => {
    for (let i = 0; i < 1000; i++) {
      const id = createRow(root, db, clients, { title: `Row ${i}`, index: 0 });
      if (i % 2) setPropertyValue(db, id, active, true);
    }
    const tree = readTree(root);
    const reading = {
      tree,
      docs: world.docs as Map<string, Y.Doc>,
      names: (id: string) => id,
      titles: () => "",
    };
    const start = performance.now();
    expect(leftOutBy({ database: clients, filters: onlyActive() }, reading).size).toBe(502);
    expect(performance.now() - start).toBeLessThan(500);
  });
});
