import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  applyView,
  createPage,
  createProperty,
  DEFAULT_VIEW,
  movePage,
  readProperties,
  readTree,
  replaceText,
  STAMP_INTERVAL_MS,
  setPropertyValue,
  stampTransaction,
  titleText,
  trashPage,
  type ViewRecord,
} from "./index.ts";
import { pagesOf } from "./schema.ts";
import { createSynced, syncedOf } from "./synced.ts";

const ALICE = "00000000-0000-4000-8000-00000000000a";
const BOB = "00000000-0000-4000-8000-00000000000b";

function renamePage(doc: Y.Doc, id: string, title: string) {
  const text = titleText(doc, id);
  if (!text) throw new Error("title");
  doc.transact(() => replaceText(text, title));
}

/** Stamps every local transaction of `doc` as `user` at the clock `now()`. */
function watch(root: Y.Doc, doc: Y.Doc, docId: string, user: string, now: () => number) {
  doc.on("afterTransaction", (tr: Y.Transaction) =>
    stampTransaction(root, user, docId, doc, tr, now()),
  );
}

describe("edit stamps", () => {
  it("records the creator, then the last editor, at most once a minute", () => {
    const root = new Y.Doc();
    let clock = 1_000_000;
    watch(root, root, "root", ALICE, () => clock);
    const id = createPage(root, { title: "Plan" });
    let page = readTree(root).get(id);
    expect(page?.createdBy).toBe(ALICE);
    expect(page?.editedAt).toBeNull();

    clock += 5_000;
    renamePage(root, id, "Plan B");
    expect(readTree(root).get(id)?.editedAt).toBe(clock);
    const first = clock;
    clock += 10_000;
    renamePage(root, id, "Plan C");
    expect(readTree(root).get(id)?.editedAt).toBe(first);
    clock += STAMP_INTERVAL_MS;
    renamePage(root, id, "Plan D");
    page = readTree(root).get(id);
    expect(page?.editedAt).toBe(clock);
    expect(page?.editedBy).toBe(ALICE);
  });

  it("ignores moves, the trash and changes received from elsewhere", () => {
    const root = new Y.Doc();
    watch(root, root, "root", ALICE, () => 5_000_000);
    const a = createPage(root, { title: "A" });
    const b = createPage(root, { title: "B" });
    movePage(root, b, { parent: a, index: 0 });
    trashPage(root, b);
    expect(readTree(root).get(b)?.editedAt).toBeNull();

    // Bob's device renames A: the update reaches Alice's copy, not stamped by her.
    const other = new Y.Doc();
    Y.applyUpdate(other, Y.encodeStateAsUpdate(root));
    renamePage(other, a, "A2");
    Y.applyUpdate(root, Y.encodeStateAsUpdate(other));
    expect(readTree(root).get(a)?.title).toBe("A2");
    expect(readTree(root).get(a)?.editedAt).toBeNull();
  });

  it("stamps a page whose content changes and the rows of a database", () => {
    const root = new Y.Doc();
    const now = () => 7_000_000;
    const page = createPage(root, { title: "Notes" });
    const base = createPage(root, { title: "Livres", kind: "database" });
    const row = createPage(root, { title: "Dune", parent: base });

    const content = new Y.Doc();
    watch(root, content, page, BOB, now);
    content.getXmlFragment("content").insert(0, [new Y.XmlElement("paragraph")]);
    expect(readTree(root).get(page)?.editedBy).toBe(BOB);

    const db = new Y.Doc();
    const author = createProperty(db, "Auteur", "text");
    pagesOf(db).set(row, new Y.Map());
    watch(root, db, base, BOB, now);
    setPropertyValue(db, row, author, "Herbert");
    expect(readTree(root).get(row)?.editedAt).toBe(7_000_000);
    expect(readTree(root).get(base)?.editedAt).toBe(7_000_000);
  });

  it("gives computed columns their values, filters and sorts", () => {
    const root = new Y.Doc();
    const db = new Y.Doc();
    const base = createPage(root, { title: "Base", kind: "database" });
    const [x, y] = ["X", "Y"].map((title) => createPage(root, { title, parent: base })) as [
      string,
      string,
    ];
    const entry = (id: string) => pagesOf(root).get(id) as Y.Map<unknown>;
    entry(x).set("createdAt", Date.UTC(2026, 0, 10, 12));
    entry(y).set("createdAt", Date.UTC(2026, 0, 10, 8));
    entry(x).set("createdBy", ALICE);
    entry(y).set("createdBy", BOB);
    entry(y).set("editedAt", Date.UTC(2026, 5, 1, 12));
    entry(y).set("editedBy", ALICE);
    const created = createProperty(db, "Créé le", "createdTime");
    const edited = createProperty(db, "Modifié le", "editedTime");
    const by = createProperty(db, "Créé par", "createdBy");
    const editor = createProperty(db, "Modifié par", "editedBy");
    const columns = readProperties(db);
    const tree = readTree(root);
    const rowY = tree.get(y);
    if (!rowY) throw new Error("row");
    const values = columns.values({}, rowY);
    expect(values.get(created)).toEqual({ start: "2026-01-10T08:00Z" });
    expect(values.get(edited)).toEqual({ start: "2026-06-01T12:00Z" });
    expect(values.get(by)).toEqual([BOB]);
    expect(values.get(editor)).toEqual([ALICE]);
    // Never edited: the creation.
    const rowX = tree.get(x);
    if (!rowX) throw new Error("row");
    expect(columns.values({}, rowX).get(editor)).toEqual([ALICE]);
    // Stored values are ignored.
    expect(columns.values({ [by]: [BOB] }).has(by)).toBe(false);

    const rows = [rowX, rowY];
    const view: ViewRecord = {
      id: DEFAULT_VIEW,
      name: "Tableau",
      type: "table",
      order: "",
      sorts: [],
      filters: [],
      hidden: [],
      columns: [],
      widths: {},
      group: null,
      date: null,
      chart: null,
    };
    const titles = (v: typeof view) =>
      applyView(rows, () => new Map(), columns, v).map((r) => r.title);
    expect(titles({ ...view, sorts: [{ property: created, direction: "asc" }] })).toEqual([
      "Y",
      "X",
    ]);
    expect(titles({ ...view, filters: [{ property: by, op: "is", value: ALICE }] })).toEqual(["X"]);
    expect(
      titles({ ...view, filters: [{ property: edited, op: "after", value: "2026-03-01" }] }),
    ).toEqual(["Y"]);
  });

  it("stamps a synced content, not the pages that show it (#36)", () => {
    const root = new Y.Doc();
    const page = createPage(root, { title: "Carnet" });
    const syncId = createSynced(root, ALICE);
    const content = new Y.Doc();
    let clock = 9_000_000;
    watch(root, content, syncId, BOB, () => clock);
    content.transact(() => content.getXmlFragment("content").insert(0, [new Y.XmlElement("p")]));
    const entry = syncedOf(root).get(syncId);
    expect(entry?.get("editedAt")).toBe(clock);
    expect(entry?.get("editedBy")).toBe(BOB);
    expect(entry?.get("createdBy")).toBe(ALICE);
    expect(readTree(root).get(page)?.editedAt).toBeNull();
    // At most once a minute, like a page.
    const first = clock;
    clock += 10_000;
    content.transact(() => content.getXmlFragment("content").insert(0, [new Y.XmlElement("p")]));
    expect(entry?.get("editedAt")).toBe(first);
  });
});
