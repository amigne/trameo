import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  addTag,
  createFolder,
  createPage,
  createTag,
  deleteTag,
  movePage,
  pagesOf,
  readTags,
  readTree,
  removeTag,
  renameTag,
  restorePage,
  setTagColor,
  TAG_COLORS,
  toggleTag,
  trashPage,
} from "./index.ts";

function exchange(a: Y.Doc, b: Y.Doc): void {
  const toB = Y.encodeStateAsUpdate(a, Y.encodeStateVector(b));
  const toA = Y.encodeStateAsUpdate(b, Y.encodeStateVector(a));
  Y.applyUpdate(b, toB);
  Y.applyUpdate(a, toA);
}

function fork(doc: Y.Doc): Y.Doc {
  const copy = new Y.Doc();
  Y.applyUpdate(copy, Y.encodeStateAsUpdate(doc));
  return copy;
}

function tagNames(doc: Y.Doc, pageId: string): string[] {
  const tags = readTags(doc);
  return tags.resolve(readTree(doc).get(pageId)?.tags ?? []).map((t) => t.name);
}

describe("dossiers et types d'éléments", () => {
  it("un dossier contient des pages et des dossiers", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc, { title: "Projets" });
    const sub = createFolder(doc, { parent: folder, title: "Archives" });
    const page = createPage(doc, { parent: sub, title: "Note" });
    const tree = readTree(doc);
    expect(tree.get(folder)?.kind).toBe("folder");
    expect(tree.get(page)?.kind).toBe("page");
    expect(tree.ancestors(page).map((p) => p.title)).toEqual(["Projets", "Archives"]);
  });

  it("une entrée sans `kind` (schéma 1) reste une page", () => {
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "Ancienne" });
    pagesOf(doc).get(id)?.delete("kind");
    expect(readTree(doc).get(id)?.kind).toBe("page");
  });

  it("un type inconnu est conservé intact à travers déplacement, corbeille et restauration", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc, { title: "Dossier" });
    const id = createPage(doc, { title: "Base" });
    const entry = pagesOf(doc).get(id);
    entry?.set("kind", "database");
    entry?.set("schemaVersion", 7);

    expect(movePage(doc, id, { parent: folder, index: 0 })).toBe(true);
    trashPage(doc, id);
    restorePage(doc, id);

    const record = readTree(doc).get(id);
    expect(record?.kind).toBe("database");
    expect(record?.parent).toBe(folder);
    expect(pagesOf(doc).get(id)?.get("schemaVersion")).toBe(7);
  });
});

describe("tags", () => {
  it("crée, attribue et retire un tag", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Note" });
    const tag = createTag(doc, "  Urgent  ");
    addTag(doc, page, tag);
    expect(tagNames(doc, page)).toEqual(["Urgent"]);
    expect(
      readTree(doc)
        .tagged(readTags(doc).aliases(tag))
        .map((p) => p.id),
    ).toEqual([page]);
    removeTag(doc, page, tag);
    expect(tagNames(doc, page)).toEqual([]);
  });

  it("un nom déjà pris, à la casse près, renvoie le tag existant", () => {
    const doc = new Y.Doc();
    const tag = createTag(doc, "Projet");
    expect(createTag(doc, "projet")).toBe(tag);
    expect(() => createTag(doc, "   ")).toThrow();
    expect(readTags(doc).tags).toHaveLength(1);
  });

  it("donne des couleurs différentes aux premiers tags", () => {
    const doc = new Y.Doc();
    const colors = ["a", "b", "c"].map((name) => {
      const id = createTag(doc, name);
      return readTags(doc).get(id)?.color;
    });
    expect(new Set(colors).size).toBe(3);
    expect(colors.every((c) => c && TAG_COLORS.includes(c))).toBe(true);
  });

  it("deux appareils qui taguent la même page hors ligne gardent les deux tags", () => {
    const a = new Y.Doc();
    const page = createPage(a, { title: "Note" });
    const urgent = createTag(a, "Urgent");
    const idee = createTag(a, "Idée");
    const b = fork(a);
    addTag(a, page, urgent);
    addTag(b, page, idee);
    exchange(a, b);
    expect(tagNames(a, page)).toEqual(["Idée", "Urgent"]);
    expect(tagNames(b, page)).toEqual(["Idée", "Urgent"]);
  });

  it("deux tags homonymes créés hors ligne sont fusionnés, de la même façon partout", () => {
    const a = new Y.Doc();
    const p1 = createPage(a, { title: "Un" });
    const p2 = createPage(a, { title: "Deux" });
    const b = fork(a);
    const ta = createTag(a, "Lecture");
    const tb = createTag(b, "lecture");
    addTag(a, p1, ta);
    addTag(b, p2, tb);
    exchange(a, b);

    for (const doc of [a, b]) {
      const tags = readTags(doc);
      expect(tags.tags).toHaveLength(1);
      const kept = tags.tags[0];
      expect(kept?.id).toBe([ta, tb].sort()[0]);
      const tagged = readTree(doc).tagged(tags.aliases(ta));
      expect(tagged.map((p) => p.title)).toEqual(["Deux", "Un"]);
    }
    // Retirer le tag fusionné l'enlève aussi sous son autre identifiant.
    removeTag(a, p2, ta);
    expect(tagNames(a, p2)).toEqual([]);
    toggleTag(a, p2, tb, []);
    expect(tagNames(a, p2)).toEqual([ta < tb ? "Lecture" : "lecture"]);
  });

  it("renomme et recolore ; refuse un nom pris", () => {
    const doc = new Y.Doc();
    const tag = createTag(doc, "Brouillon");
    createTag(doc, "Final");
    expect(renameTag(doc, tag, "final")).toBe("taken");
    expect(renameTag(doc, tag, "  ")).toBe("empty");
    expect(renameTag(doc, tag, "À relire")).toBe("renamed");
    setTagColor(doc, tag, "green");
    expect(readTags(doc).get(tag)).toMatchObject({ name: "À relire", color: "green" });
  });

  it("supprimer un tag le retire de toutes les pages", () => {
    const doc = new Y.Doc();
    const p1 = createPage(doc, { title: "Un" });
    const p2 = createPage(doc, { title: "Deux" });
    const tag = createTag(doc, "Temporaire");
    addTag(doc, p1, tag);
    addTag(doc, p2, tag);
    deleteTag(doc, tag);
    expect(readTags(doc).tags).toHaveLength(0);
    expect(readTree(doc).get(p1)?.tags).toEqual([]);
    expect(readTree(doc).get(p2)?.tags).toEqual([]);
  });

  it("un tag supprimé ailleurs pendant qu'on l'attribue hors ligne est ignoré", () => {
    const a = new Y.Doc();
    const page = createPage(a, { title: "Note" });
    const tag = createTag(a, "Éphémère");
    const b = fork(a);
    deleteTag(a, tag);
    addTag(b, page, tag);
    exchange(a, b);
    expect(tagNames(a, page)).toEqual([]);
    expect(readTags(b).tags).toHaveLength(0);
  });

  it("les pages à la corbeille n'apparaissent pas dans un tag", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc, { title: "Dossier" });
    const page = createPage(doc, { parent: folder, title: "Note" });
    const tag = createTag(doc, "Suivi");
    addTag(doc, page, tag);
    trashPage(doc, folder);
    expect(readTree(doc).tagged(readTags(doc).aliases(tag))).toEqual([]);
  });
});
