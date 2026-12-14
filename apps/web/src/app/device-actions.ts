/**
 * The core actions a device runs without a network (#246), on the workspace's root
 * document: create a page (from a template), set properties, add or remove tags, move or
 * trash a page. What they cannot do here (a database row's values, a page's content)
 * throws `NeedsServer`: the run stops before it and the server continues it.
 */
import {
  addTag,
  createFromTemplate,
  createPage,
  createTag,
  movePage,
  readProperties,
  readTags,
  readTree,
  removeTag,
  setPropertyValue,
  titleText,
  trashPage,
} from "@trameo/workspace";
import type * as Y from "yjs";
import { type Config, type LocalAction, NeedsServer, StepFailed } from "./automation-engine.ts";
import { fillFromTemplate } from "./templates.tsx";

/** Actions run here; `core.insert_blocks` and `core.check_tasks` change page contents,
 * which the server does. */
export const DEVICE_ACTIONS = new Set([
  "core.create_page",
  "core.set_properties",
  "core.change_tags",
  "core.move_page",
]);

const text = (value: unknown) => (typeof value === "string" ? value.trim() : "");
const names = (value: unknown) =>
  (Array.isArray(value) ? value.map(String) : text(value).split(","))
    .map((name) => name.trim())
    .filter(Boolean);

function page(root: Y.Doc, config: Config): string {
  const id = text(config.page);
  if (!id) throw new StepFailed("No page to change.");
  // Not in the tree here: a page this device does not know yet, or a database row.
  if (!readTree(root).get(id)) throw new NeedsServer("page");
  return id;
}

async function createPageAction(root: Y.Doc, config: Config) {
  const parent = text(config.folder) || null;
  const template = text(config.template);
  const tree = readTree(root);
  if (parent && !tree.get(parent)) throw new NeedsServer("folder");
  const title = text(config.title);
  if (template) {
    if (!tree.get(template)) throw new NeedsServer("template");
    const id = createFromTemplate(root, template, { parent });
    if (title) titleText(root, id)?.insert(0, title);
    await fillFromTemplate(root, template, id);
    return { page_id: id };
  }
  return { page_id: createPage(root, { parent, title }) };
}

function setProperties(root: Y.Doc, config: Config) {
  const id = page(root, config);
  const values = config.values;
  if (!values || typeof values !== "object") return {};
  const properties = readProperties(root);
  for (const [key, value] of Object.entries(values)) {
    const property = properties.get(key) ?? properties.byName(key);
    if (!property) throw new NeedsServer("property");
    try {
      setPropertyValue(root, id, property.id, value as never);
    } catch {
      throw new NeedsServer("value");
    }
  }
  return {};
}

function changeTags(root: Y.Doc, config: Config) {
  const id = page(root, config);
  for (const name of names(config.add)) {
    const tag = readTags(root).byName(name)?.id ?? createTag(root, name);
    addTag(root, id, tag);
  }
  for (const name of names(config.remove)) {
    const tag = readTags(root).byName(name);
    if (tag) removeTag(root, id, tag.id);
  }
  return {};
}

function move(root: Y.Doc, config: Config) {
  const id = page(root, config);
  if (config.trash === true) {
    trashPage(root, id);
    return {};
  }
  const parent = text(config.folder) || null;
  if (parent && !readTree(root).get(parent)) throw new NeedsServer("folder");
  const end = readTree(root).children(parent).length;
  if (!movePage(root, id, { parent, index: end })) {
    throw new StepFailed("The page cannot be moved there.");
  }
  return {};
}

export function deviceActions(
  root: Y.Doc,
  allowed: ReadonlySet<string>,
): (action: string) => LocalAction | undefined {
  return (action) => {
    if (!allowed.has(action) || !DEVICE_ACTIONS.has(action)) return undefined;
    switch (action) {
      case "core.create_page":
        return (config) => createPageAction(root, config);
      case "core.set_properties":
        return async (config) => setProperties(root, config);
      case "core.change_tags":
        return async (config) => changeTags(root, config);
      case "core.move_page":
        return async (config) => move(root, config);
      default:
        return undefined;
    }
  };
}
