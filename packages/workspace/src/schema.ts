/**
 * Schéma du document Yjs racine d'un espace : l'arborescence des pages.
 *
 * Partagé avec `server/src/trameo/documents/tree.py`, qui le lit pour la projection et
 * crée l'état initial d'un espace. Les deux côtés doivent rester identiques.
 *
 *   pages: Y.Map<pageId, Y.Map>
 *     parent     string | null   page parente, null à la racine
 *     order      string          clé d'ordre fractionnaire parmi les sœurs
 *     title      Y.Text          titre (fusion caractère par caractère)
 *     icon       string | null   émoji
 *     trashedAt  number | null   date de mise à la corbeille (ms)
 *     createdAt  number          date de création (ms)
 *   meta: Y.Map
 *     schema     number          version du schéma
 *
 * Pourquoi une carte à plat avec un pointeur `parent`, et pas des tableaux imbriqués :
 * avec des tableaux, déplacer une page revient à la supprimer puis la réinsérer, et deux
 * déplacements simultanés la dupliquent. Ici, un déplacement modifie deux champs et le
 * dernier écrit l'emporte : la page reste unique.
 */
import type * as Y from "yjs";

export const SCHEMA_VERSION = 1;
export const PAGES = "pages";
export const META = "meta";

/** Identifiants de page : UUID en minuscules (même règle que le serveur). */
export const PAGE_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export type PageEntry = Y.Map<unknown>;

export function pagesOf(doc: Y.Doc): Y.Map<PageEntry> {
  return doc.getMap<PageEntry>(PAGES);
}

/** Une page telle que lue dans le document, après validation. */
export interface PageRecord {
  readonly id: string;
  /** Parent effectif : cycles cassés et parents absents ramenés à la racine. */
  readonly parent: string | null;
  readonly order: string;
  readonly title: string;
  readonly icon: string | null;
  readonly trashedAt: number | null;
  readonly createdAt: number;
}
