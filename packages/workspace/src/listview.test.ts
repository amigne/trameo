import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  addTag,
  CREATED_COLUMN,
  createFolder,
  createPage,
  createProperty,
  createTag,
  DEFAULT_LIST_COLUMNS,
  deleteProperty,
  KIND_COLUMN,
  LIST_VIEW,
  listColumns,
  listItems,
  readProperties,
  readTags,
  readTree,
  setListView,
  setPropertyValue,
  TAGS_COLUMN,
} from "./index.ts";
import { pagesOf } from "./schema.ts";

describe("folder list views (#4)", () => {
  it("keeps columns, sort and filters on the folder, the default removing the key", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc, { title: "Projets" });
    const tree = () => readTree(doc);
    expect(tree().get(folder)?.listView.columns).toEqual(DEFAULT_LIST_COLUMNS);
    const status = createProperty(doc, "Avancement", "number");
    setListView(doc, folder, {
      columns: [status, TAGS_COLUMN, status],
      sort: { property: status, direction: "desc" },
      filters: [{ property: status, op: "gt", value: 10 }],
    });
    const view = tree().get(folder)?.listView;
    expect(view?.columns).toEqual([status, TAGS_COLUMN]);
    expect(view?.sort).toEqual({ property: status, direction: "desc" });
    setListView(doc, folder, { columns: [...DEFAULT_LIST_COLUMNS], sort: null, filters: [] });
    expect((pagesOf(doc).get(folder) as Y.Map<unknown>).has(LIST_VIEW)).toBe(false);
  });

  it("filters and sorts the items, ignoring deleted properties", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc, { title: "Projets" });
    const [a, b, c] = ["A", "B", "C"].map((title) =>
      createPage(doc, { title, parent: folder }),
    ) as [string, string, string];
    const sub = createFolder(doc, { title: "Sous-dossier", parent: folder });
    const status = createProperty(doc, "Avancement", "number");
    setPropertyValue(doc, a, status, 20);
    setPropertyValue(doc, b, status, 80);
    const tag = createTag(doc, "urgent");
    addTag(doc, c, tag);
    const titles = (view: Parameters<typeof listItems>[1]) => {
      const tree = readTree(doc);
      return listItems(tree.children(folder), view, readProperties(doc), readTags(doc)).map(
        (p) => p.title,
      );
    };
    const base = { columns: [status], filters: [] };
    expect(titles({ ...base, sort: { property: status, direction: "desc" } })).toEqual([
      "B",
      "A",
      "C",
      "Sous-dossier",
    ]);
    expect(titles({ ...base, sort: { property: KIND_COLUMN, direction: "asc" } })[0]).toBe(
      "Sous-dossier",
    );
    expect(
      titles({
        ...base,
        sort: null,
        filters: [{ property: TAGS_COLUMN, op: "contains", value: tag }],
      }),
    ).toEqual(["C"]);
    expect(
      titles({ ...base, sort: null, filters: [{ property: CREATED_COLUMN, op: "notEmpty" }] }),
    ).toHaveLength(4);
    deleteProperty(doc, status);
    const props = readProperties(doc);
    expect(listColumns({ ...base, sort: null }, props)).toEqual([]);
    expect(
      titles({
        ...base,
        sort: { property: status, direction: "desc" },
        filters: [{ property: status, op: "gt", value: 50 }],
      }),
    ).toEqual(["A", "B", "C", "Sous-dossier"]);
    expect(sub).toBeTruthy();
  });
});
