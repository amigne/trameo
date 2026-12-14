/**
 * Template content of database rows (#347): the application side of `RowTemplateHost`.
 * The block of a row page shows the template its database names, filled with the row's
 * values, in a read-only editor. It is rendered again whenever a value, the row's name or
 * the template changes, on every device and offline: nothing of it is stored in the row.
 * The server renders it the same way for exports, search and the assistant
 * (`documents/row_template.py`).
 */
import { prosemirrorJSONToYXmlFragment, yXmlFragmentToProsemirrorJSON } from "@tiptap/y-tiptap";
import {
  CONTENT_FIELD,
  dateHostOf,
  type Editor,
  fileHostOf,
  type JSONContent,
  PageEditor,
  pageHostOf,
  peopleHostOf,
  type RowTemplateEmbedProps,
  type RowTemplateHost,
} from "@trameo/editor";
import {
  CONTENT_TEMPLATE,
  databaseOf,
  pagesOf,
  rawValues,
  renameColumnText,
  renderRowTemplate,
  rowVariables,
  TEMPLATE_CONTENT,
  type TemplateNode,
  type TreeSnapshot,
} from "@trameo/workspace";
import { useEffect, useMemo, useSyncExternalStore } from "react";
import * as Y from "yjs";
import { registry } from "../modules.ts";
import { t } from "./i18n.ts";
import { usePageTitles } from "./page-titles.ts";
import { useMembers } from "./people.ts";
import { holdDocument, useDocument } from "./sync.ts";
import { useProperties, useWorkspace } from "./workspace.tsx";

/** The template a database shows in its rows, if it is still a template outside the trash. */
export function contentTemplateOf(tree: TreeSnapshot, databaseId: string): string | null {
  const id = tree.get(databaseId)?.contentTemplate ?? null;
  if (id === null) return null;
  const template = tree.get(id);
  return template?.isTemplate && !tree.isInTrash(id) ? id : null;
}

const NO_CONTENT: TemplateNode = { type: "doc", content: [] };

/** The content of a document as ProseMirror JSON, kept up to date. */
function useContentJSON(doc: Y.Doc | null): TemplateNode {
  const store = useMemo(() => {
    const read = (): TemplateNode =>
      doc
        ? (yXmlFragmentToProsemirrorJSON(doc.getXmlFragment(CONTENT_FIELD)) as TemplateNode)
        : NO_CONTENT;
    let snapshot = read();
    return {
      subscribe(onChange: () => void) {
        if (!doc) return () => {};
        const fragment = doc.getXmlFragment(CONTENT_FIELD);
        const refresh = () => {
          snapshot = read();
          onChange();
        };
        fragment.observeDeep(refresh);
        refresh();
        return () => fragment.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

const NO_VALUES: Readonly<Record<string, unknown>> = {};

/** Raw values of a row in its database document, kept up to date. */
function useRowRaw(db: Y.Doc | null, rowId: string): Readonly<Record<string, unknown>> {
  const store = useMemo(() => {
    const read = () => {
      const entry = db ? pagesOf(db).get(rowId) : undefined;
      return entry instanceof Y.Map ? rawValues(entry) : NO_VALUES;
    };
    let snapshot = read();
    return {
      subscribe(onChange: () => void) {
        if (!db) return () => {};
        const rows = pagesOf(db);
        const refresh = () => {
          snapshot = read();
          onChange();
        };
        rows.observeDeep(refresh);
        refresh();
        return () => rows.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [db, rowId]);
  return useSyncExternalStore(store.subscribe, store.get);
}

function Note({ children }: { children: string }) {
  return <p className="trameo-template-content-note">{children}</p>;
}

function Rendered({
  pageId,
  databaseId,
  templateId,
  parent,
}: {
  pageId: string;
  databaseId: string;
  templateId: string;
  parent: Editor;
}) {
  const { tree } = useWorkspace();
  const database = useDocument(databaseId);
  const template = useDocument(templateId);
  const columns = useProperties(database.document?.doc ?? null);
  const raw = useRowRaw(database.document?.doc ?? null, pageId);
  const content = useContentJSON(template.document?.doc ?? null);
  const members = useMembers();
  const titles = usePageTitles();
  const record = tree.get(pageId);
  const rendered = useMemo(() => {
    if (!record) return null;
    const stamps = {
      createdAt: record.createdAt,
      createdBy: record.createdBy,
      editedAt: record.editedAt,
      editedBy: record.editedBy,
      title: record.title,
    };
    const values = columns.values(raw, stamps, { names: members.name, titles });
    const variables = rowVariables(record, columns.properties, values, {
      person: members.name,
      page: (id) => titles(id) || null,
    });
    return renderRowTemplate(content, variables);
  }, [record, columns, raw, members.name, titles, content]);
  const key = rendered ? JSON.stringify(rendered.content) : "";
  // biome-ignore lint/correctness/useExhaustiveDependencies: `key` describes the rendered content.
  const doc = useMemo(() => {
    const next = new Y.Doc();
    if (rendered && rendered.content.length > 0) {
      prosemirrorJSONToYXmlFragment(
        parent.schema,
        { type: "doc", content: rendered.content } as JSONContent,
        next.getXmlFragment(CONTENT_FIELD),
      );
    }
    return next;
  }, [key, parent.schema]);
  useEffect(() => () => doc.destroy(), [doc]);

  if (template.denied === "read" || database.denied === "read") {
    return <Note>{t("You do not have access to this content.")}</Note>;
  }
  if (!template.loaded || !database.loaded || !rendered) {
    return <Note>{t("Loading…")}</Note>;
  }
  if (rendered.content.length === 0) {
    return <Note>{t("The template of this database is empty.")}</Note>;
  }
  return (
    <>
      <PageEditor
        doc={doc}
        registry={registry}
        editable={false}
        placeholder=""
        label={t("Template content")}
        files={fileHostOf(parent)}
        pages={pageHostOf(parent)}
        people={peopleHostOf(parent)}
        dates={dateHostOf(parent)}
      />
      {rendered.unknown.length > 0 && (
        <p className="trameo-template-content-error">
          {t("Unknown columns: {{variables}}", { variables: rendered.unknown.join(", ") })}
        </p>
      )}
    </>
  );
}

function RowTemplateEmbed({ pageId, parent }: RowTemplateEmbedProps) {
  const { tree } = useWorkspace();
  const databaseId = databaseOf(tree, pageId);
  const templateId = databaseId ? contentTemplateOf(tree, databaseId) : null;
  if (!databaseId || !templateId) {
    return (
      <Note>{t("This block shows content only in a row of a database with a template.")}</Note>
    );
  }
  return (
    <Rendered pageId={pageId} databaseId={databaseId} templateId={templateId} parent={parent} />
  );
}

/** The template content of the rows, for the editor of a page. */
export function useRowTemplateHost(pageId: string): RowTemplateHost {
  return useMemo(() => ({ Embed: RowTemplateEmbed, pageId }), [pageId]);
}

/** True if a content holds a template content block at its top level. */
function hasBlock(doc: Y.Doc): boolean {
  return doc
    .getXmlFragment(CONTENT_FIELD)
    .toArray()
    .some((node) => node instanceof Y.XmlElement && node.nodeName === TEMPLATE_CONTENT);
}

/**
 * Puts a template content block at the top of rows (a new row, or "Add the block to all
 * rows"); a row that already has one is left as it is. Resolves to the number of rows
 * changed.
 */
export async function addTemplateBlock(rowIds: readonly string[]): Promise<number> {
  let added = 0;
  for (const id of rowIds) {
    const held = await holdDocument(id);
    try {
      if (hasBlock(held.doc)) continue;
      held.doc.transact(() => {
        held.doc.getXmlFragment(CONTENT_FIELD).insert(0, [new Y.XmlElement(TEMPLATE_CONTENT)]);
      });
      added += 1;
    } finally {
      held.release();
    }
  }
  return added;
}

/** Renames are written in order: a name typed letter by letter renames step by step. */
let renaming: Promise<void> = Promise.resolve();

/**
 * A column of a database was renamed: the variables of its template follow (#347). The
 * template's text is changed where `{{prop:<old name>}}` appears, formatting kept.
 */
export function renameInTemplate(root: Y.Doc, databaseId: string, from: string, to: string) {
  const id = root.getMap<Y.Map<unknown>>("pages").get(databaseId)?.get(CONTENT_TEMPLATE);
  if (typeof id !== "string" || from === to) return;
  renaming = renaming
    .then(async () => {
      const held = await holdDocument(id);
      try {
        held.doc.transact(() => renameIn(held.doc.getXmlFragment(CONTENT_FIELD), from, to));
      } finally {
        held.release();
      }
    })
    .catch(() => undefined);
}

function renameIn(node: Y.XmlFragment | Y.XmlElement, from: string, to: string) {
  for (const child of node.toArray()) {
    if (child instanceof Y.XmlElement) renameIn(child, from, to);
    else if (child instanceof Y.XmlText) renameText(child, from, to);
  }
}

function renameText(text: Y.XmlText, from: string, to: string) {
  let offset = 0;
  const edits: Array<{ at: number; length: number; value: string; attributes: object }> = [];
  for (const op of text.toDelta() as Array<{ insert: unknown; attributes?: object }>) {
    if (typeof op.insert !== "string") {
      offset += 1;
      continue;
    }
    const renamed = renameColumnText(op.insert, from, to);
    if (renamed !== null) {
      edits.push({
        at: offset,
        length: op.insert.length,
        value: renamed,
        attributes: op.attributes ?? {},
      });
    }
    offset += op.insert.length;
  }
  for (const edit of edits.reverse()) {
    text.delete(edit.at, edit.length);
    text.insert(edit.at, edit.value, edit.attributes);
  }
}
