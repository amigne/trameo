/**
 * Content of a template when a page is made from it (#19, #32; ADR 0026).
 *
 * - **Inheritance**: a template may name a parent template (`templateParent` on its root
 *   entry). A paragraph holding only `{{PARENT}}` takes the parent's content, itself
 *   expanded, at the time a page is made: a change of the parent shows in the pages made
 *   afterwards, never in pages already made.
 * - **Variables**: `{{date}}`, `{{time}}`, `{{title}}`, `{{author}}`: English names, the same
 *   in every language of the interface (I18N)
 *   are replaced in the text, formatting kept.
 */
import * as Y from "yjs";

type Block = Y.XmlElement | Y.XmlText;

const PARENT_MACRO = /^\s*\{\{\s*parent\s*\}\}\s*$/i;
const VARIABLE = /\{\{\s*(date|time|title|author)\s*\}\}/gi;

export interface TemplateVariables {
  readonly date: string;
  readonly time: string;
  readonly title: string;
  readonly author: string;
}

function plainText(node: Block): string {
  if (node instanceof Y.XmlText) {
    return node
      .toDelta()
      .map((d: { insert: unknown }) => (typeof d.insert === "string" ? d.insert : ""))
      .join("");
  }
  return node
    .toArray()
    .map((child) =>
      child instanceof Y.XmlElement || child instanceof Y.XmlText ? plainText(child) : "",
    )
    .join("");
}

/** A text holding only `{{PARENT}}`. */
export function isParentMacroText(text: string): boolean {
  return PARENT_MACRO.test(text);
}

/** A top-level paragraph holding only `{{PARENT}}`. */
export function isParentMacro(node: unknown): boolean {
  return (
    node instanceof Y.XmlElement &&
    node.nodeName === "paragraph" &&
    PARENT_MACRO.test(plainText(node))
  );
}

/**
 * Blocks an expansion may go through, `{{PARENT}}` lines included (#456): beyond them, the
 * rest is dropped. A chain of templates each repeating `{{PARENT}}` grows as m^k. Same
 * bound on the server (`automation_ops.py`).
 */
export const MAX_TEMPLATE_BLOCKS = 5000;

/**
 * Size of the blocks an expansion copies, in characters of their serialized form (#522):
 * one large block repeated through the chain counts for its size, not as one block. Same
 * bound on the server (`automation_ops.py`).
 */
export const MAX_TEMPLATE_SIZE = 2_000_000;

/**
 * Copies (not integrated yet) of the blocks of a template, `{{PARENT}}` replaced by the
 * parent's blocks, recursively. A cycle or a missing parent drops the macro. At most
 * `MAX_TEMPLATE_BLOCKS` blocks are gone through, and `MAX_TEMPLATE_SIZE` copied: the rest
 * is dropped.
 */
export function expandTemplate(
  templateId: string,
  contentOf: (id: string) => Y.XmlFragment | null,
  parentOf: (id: string) => string | null,
): Block[] {
  let budget = MAX_TEMPLATE_BLOCKS;
  let room = MAX_TEMPLATE_SIZE;
  const walk = (id: string, seen: ReadonlySet<string>): Block[] => {
    const fragment = contentOf(id);
    if (!fragment) return [];
    const parent = parentOf(id);
    const out: Block[] = [];
    for (const node of fragment.toArray()) {
      if (!(node instanceof Y.XmlElement || node instanceof Y.XmlText)) continue;
      if (budget <= 0) break;
      budget -= 1;
      // Counted before it is read, the line that stands for the parent as well.
      room -= node.toJSON().length;
      if (room < 0) {
        budget = 0;
        break;
      }
      if (isParentMacro(node)) {
        if (parent !== null && !seen.has(parent)) {
          out.push(...walk(parent, new Set([...seen, parent])));
        }
        continue;
      }
      out.push(node.clone());
    }
    return out;
  };
  return walk(templateId, new Set([templateId]));
}

function variableValue(name: string, vars: TemplateVariables): string {
  switch (name.toLowerCase()) {
    case "date":
      return vars.date;
    case "time":
      return vars.time;
    case "title":
      return vars.title;
    default:
      return vars.author;
  }
}

/** Replaces the variables in a text (for a title). */
export function fillText(text: string, vars: TemplateVariables): string {
  return text.replace(VARIABLE, (_match, name: string) => variableValue(name, vars));
}

/**
 * Characters the variables may add to a template: those after that stay as written. Same
 * bound in Python (`automation_ops.MAX_FILLED`).
 */
export const MAX_TEMPLATE_FILLED = 1_000_000;

function fillXmlText(text: Y.XmlText, vars: TemplateVariables, room: { left: number }): void {
  const edits: Array<{ at: number; length: number; value: string; attributes: object }> = [];
  let offset = 0;
  for (const op of text.toDelta() as Array<{ insert: unknown; attributes?: object }>) {
    if (typeof op.insert !== "string") {
      offset += 1;
      continue;
    }
    for (const match of op.insert.matchAll(VARIABLE)) {
      const value = variableValue(match[1] ?? "", vars);
      if (value.length > room.left) continue;
      room.left -= value.length;
      edits.push({
        at: offset + (match.index ?? 0),
        length: match[0].length,
        value,
        attributes: op.attributes ?? {},
      });
    }
    offset += op.insert.length;
  }
  // From the end, so earlier offsets stay right.
  for (const edit of edits.reverse()) {
    text.delete(edit.at, edit.length);
    if (edit.value) text.insert(edit.at, edit.value, edit.attributes);
  }
}

/** Replaces the variables in every text of an integrated fragment. */
export function fillVariables(
  fragment: Y.XmlFragment | Y.XmlElement,
  vars: TemplateVariables,
): void {
  const room = { left: MAX_TEMPLATE_FILLED };
  const walk = (node: Y.XmlFragment | Y.XmlElement) => {
    for (const child of node.toArray()) {
      if (child instanceof Y.XmlText) fillXmlText(child, vars, room);
      else if (child instanceof Y.XmlElement) walk(child);
    }
  };
  const doc = fragment.doc;
  if (doc) doc.transact(() => walk(fragment));
  else walk(fragment);
}

/**
 * A template's content ready to use, in a document of its own (`field`): inheritance
 * expanded, variables replaced.
 */
export function renderTemplate(
  templateId: string,
  contentOf: (id: string) => Y.XmlFragment | null,
  parentOf: (id: string) => string | null,
  vars: TemplateVariables,
  field = "content",
): Y.Doc {
  const out = new Y.Doc();
  const fragment = out.getXmlFragment(field);
  const blocks = expandTemplate(templateId, contentOf, parentOf);
  out.transact(() => fragment.insert(0, blocks));
  fillVariables(fragment, vars);
  return out;
}
