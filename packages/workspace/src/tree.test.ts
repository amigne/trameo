import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createPage,
  effectiveParents,
  emptyTrash,
  movePage,
  purgePage,
  readTree,
  replaceText,
  restorePage,
  setPageWidth,
  titleText,
  trashPage,
} from "./index.ts";

/** Deux appareils qui se synchronisent après avoir travaillé chacun de leur côté. */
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

/** L'arbre visible sous forme lisible : « titre[enfants] ». */
function shape(doc: Y.Doc, parent: string | null = null): string {
  const tree = readTree(doc);
  return tree
    .children(parent)
    .map((page) => {
      const children = shape(doc, page.id);
      return children ? `${page.title}[${children}]` : page.title;
    })
    .join(",");
}

describe("arborescence", () => {
  it("crée des pages dans l'ordre, à la racine et en sous-pages", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    createPage(doc, { title: "C" });
    createPage(doc, { title: "B", index: 1 });
    createPage(doc, { title: "A1", parent: a });
    expect(shape(doc)).toBe("A[A1],B,C");
    expect(readTree(doc).ancestors(readTree(doc).children(a)[0]?.id ?? "")).toHaveLength(1);
  });

  it("déplace une page et refuse de la mettre sous elle-même", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    const b = createPage(doc, { title: "B" });
    const a1 = createPage(doc, { title: "A1", parent: a });
    expect(movePage(doc, b, { parent: a, index: 0 })).toBe(true);
    expect(shape(doc)).toBe("A[B,A1]");
    expect(movePage(doc, a, { parent: a1, index: 0 })).toBe(false);
    expect(movePage(doc, a, { parent: a, index: 0 })).toBe(false);
    expect(movePage(doc, a1, { parent: null, index: 0 })).toBe(true);
    expect(shape(doc)).toBe("A1,A[B]");
  });

  it("casse un cycle sur le plus petit identifiant, comme le serveur", () => {
    const [a, b, c, d] = ["1", "2", "3", "4"].map((n) => `0000000${n}-0000-4000-8000-000000000000`);
    const parents = effectiveParents([
      { id: a as string, parent: b as string },
      { id: b as string, parent: c as string },
      { id: c as string, parent: a as string },
      { id: d as string, parent: c as string },
    ]);
    expect(Object.fromEntries(parents)).toEqual({
      [a as string]: null,
      [b as string]: c,
      [c as string]: a,
      [d as string]: c,
    });
  });
});

describe("largeur de page", () => {
  it("vaut « étroite » par défaut et n'écrit rien pour elle", () => {
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "A" });
    const get = () => readTree(doc).get(id)?.width;
    expect(get()).toBe("narrow");
    setPageWidth(doc, id, "full");
    expect(get()).toBe("full");
    setPageWidth(doc, id, "narrow");
    expect(get()).toBe("narrow");
    expect(doc.getMap<Y.Map<unknown>>("pages").get(id)?.has("width")).toBe(false);
  });

  it("une valeur inconnue (version plus récente) se lit comme « étroite »", () => {
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "A" });
    doc.getMap<Y.Map<unknown>>("pages").get(id)?.set("width", "giant");
    expect(readTree(doc).get(id)?.width).toBe("narrow");
  });
});

describe("modifications simultanées", () => {
  it("deux pages créées au même endroit apparaissent toutes les deux, dans le même ordre", () => {
    const base = new Y.Doc();
    createPage(base, { title: "Existante" });
    const a = fork(base);
    const b = fork(base);
    createPage(a, { title: "Depuis A" });
    createPage(b, { title: "Depuis B" });
    exchange(a, b);
    expect(shape(a)).toBe(shape(b));
    expect(shape(a).split(",").sort()).toEqual(["Depuis A", "Depuis B", "Existante"]);
    // On peut encore insérer entre deux clés identiques.
    createPage(a, { title: "Entre", index: 2 });
    expect(shape(a).split(",")).toHaveLength(4);
  });

  it("deux déplacements croisés ne font disparaître aucune page", () => {
    const base = new Y.Doc();
    const p = createPage(base, { title: "P" });
    const q = createPage(base, { title: "Q" });
    const a = fork(base);
    const b = fork(base);
    expect(movePage(a, p, { parent: q, index: 0 })).toBe(true);
    expect(movePage(b, q, { parent: p, index: 0 })).toBe(true);
    exchange(a, b);
    expect(shape(a)).toBe(shape(b));
    expect(["P[Q]", "Q[P]"]).toContain(shape(a));
  });

  it("une page déplacée à deux endroits différents finit à un seul", () => {
    const base = new Y.Doc();
    const x = createPage(base, { title: "X" });
    const y = createPage(base, { title: "Y" });
    const page = createPage(base, { title: "Page" });
    const a = fork(base);
    const b = fork(base);
    movePage(a, page, { parent: x, index: 0 });
    movePage(b, page, { parent: y, index: 0 });
    exchange(a, b);
    expect(shape(a)).toBe(shape(b));
    expect(["X[Page],Y", "X,Y[Page]"]).toContain(shape(a));
  });

  it("deux personnes modifient le même titre à des endroits différents", () => {
    const base = new Y.Doc();
    const id = createPage(base, { title: "Réunion" });
    const a = fork(base);
    const b = fork(base);
    replaceText(titleText(a, id) as Y.Text, "Réunion d'équipe");
    replaceText(titleText(b, id) as Y.Text, "📅 Réunion");
    exchange(a, b);
    expect(readTree(a).get(id)?.title).toBe("📅 Réunion d'équipe");
    expect(readTree(b).get(id)?.title).toBe("📅 Réunion d'équipe");
  });
});

describe("titre", () => {
  it("ne coupe jamais un émoji", () => {
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "A😀B" });
    const text = titleText(doc, id) as Y.Text;
    replaceText(text, "A😁B");
    expect(text.toString()).toBe("A😁B");
    replaceText(text, "");
    expect(text.toString()).toBe("");
  });
});

describe("corbeille", () => {
  it("masque la branche, ne liste que son sommet, puis la restaure", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    createPage(doc, { title: "A1", parent: a });
    createPage(doc, { title: "B" });
    trashPage(doc, a, 1000);
    expect(shape(doc)).toBe("B");
    expect(readTree(doc).trash.map((p) => p.title)).toEqual(["A"]);
    restorePage(doc, a);
    expect(shape(doc)).toBe("A[A1],B");
  });

  it("restaure à la racine une page dont la parente est à la corbeille", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    const a1 = createPage(doc, { title: "A1", parent: a });
    trashPage(doc, a1, 1000);
    trashPage(doc, a, 2000);
    // A1 est sous A : seule A apparaît dans la corbeille…
    expect(readTree(doc).trash.map((p) => p.title)).toEqual(["A"]);
    // … mais A1, ouverte directement, peut être restaurée seule.
    restorePage(doc, a1);
    expect(shape(doc)).toBe("A1");
  });

  it("supprime définitivement une branche, ou vide la corbeille", () => {
    const doc = new Y.Doc();
    const a = createPage(doc, { title: "A" });
    createPage(doc, { title: "A1", parent: a });
    const b = createPage(doc, { title: "B" });
    expect(purgePage(doc, a)).toHaveLength(2);
    expect(readTree(doc).pages.size).toBe(1);
    trashPage(doc, b);
    expect(emptyTrash(doc)).toEqual([b]);
    expect(readTree(doc).pages.size).toBe(0);
  });

  it("ignore les entrées mal formées écrites par un autre client", () => {
    const doc = new Y.Doc();
    const pages = doc.getMap("pages");
    pages.set("pas-un-uuid", new Y.Map());
    pages.set("00000000-0000-4000-8000-000000000000", "pas une carte");
    const ok = createPage(doc, { title: "Ok" });
    expect([...readTree(doc).pages.keys()]).toEqual([ok]);
  });
});

describe("built-in page attributes (#4)", () => {
  it("locks, unlocks and keeps cleaned aliases", async () => {
    const { createPage, setAliases, setLocked } = await import("./index.ts");
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "Réunions" });
    expect(readTree(doc).get(id)?.locked).toBe(false);
    setLocked(doc, id, true);
    expect(readTree(doc).get(id)?.locked).toBe(true);
    setLocked(doc, id, false);
    expect(readTree(doc).get(id)?.locked).toBe(false);
    setAliases(doc, id, ["  Comptes   rendus ", "", "comptes rendus", "CR"]);
    expect(readTree(doc).get(id)?.aliases).toEqual(["Comptes rendus", "CR"]);
    setAliases(doc, id, []);
    expect(readTree(doc).get(id)?.aliases).toEqual([]);
  });
});
