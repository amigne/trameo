/**
 * Templates (ADR 0017, slice 3; #19): the "Templates" page, pages created from a template,
 * a template made from a page, a template applied to a page. Attributes are copied in the
 * root document (`@trameo/workspace`); the content is copied here, document to document.
 */

import { yXmlFragmentToProsemirrorJSON } from "@tiptap/y-tiptap";
import type { BlockNode, TemplateHost } from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import {
  Button,
  Dialog,
  Menu,
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
  MenuTrigger,
} from "@trameo/ui";
import {
  copyTemplateChain,
  createFromTemplate,
  createRow,
  createRowFromTemplate,
  createRowTemplate,
  createTemplate,
  databaseRows,
  fillText,
  isContentEmpty,
  type PageRecord,
  readTree,
  renderTemplate,
  setContentTemplate,
  setDefaultTemplate,
  setTemplateParent,
  type TemplateVariables,
  type TreeSnapshot,
  templateChain,
  templateFromPage,
  titleText,
  trashPage,
} from "@trameo/workspace";
import {
  ChevronDown,
  Copy,
  FilePen,
  FilePlus,
  LayoutTemplate,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type * as Y from "yjs";
import { useDocumentTitle } from "./document-title.ts";
import { Header } from "./Header.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { addTemplateBlock } from "./row-template.tsx";
import {
  duplicateRowTemplate,
  RowTemplateDialogs,
  useRowTemplateDialog,
} from "./row-template-actions.tsx";
import { contentTemplateOf, rowTemplateGroups } from "./row-template-model.ts";
import { holdDocument } from "./sync.ts";
import { templateAuthor } from "./template-author.ts";
import { notify } from "./toasts.tsx";
import { requestTitleFocus, setExpanded } from "./ui-state.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

const CONTENT = "content";

/**
 * Copies the content of a page into another one when that one is still empty. Resolves to
 * false when the target already had content (it is never overwritten).
 */
export async function copyContent(fromId: string, toId: string): Promise<boolean> {
  const [from, to] = await Promise.all([holdDocument(fromId), holdDocument(toId)]);
  try {
    if (isContentEmpty(from.doc, CONTENT)) return true;
    if (!isContentEmpty(to.doc, CONTENT)) return false;
    to.doc.transact(() => {
      const fragment = to.doc.getXmlFragment(CONTENT);
      if (fragment.length > 0) fragment.delete(0, fragment.length);
    });
    // The template's items, as they are: the two documents stay independent afterwards.
    const blocks = from.doc.getXmlFragment(CONTENT).toArray();
    to.doc.transact(() => {
      to.doc.getXmlFragment(CONTENT).insert(
        0,
        blocks.map((block) => (block as Y.XmlElement | Y.XmlText).clone()),
      );
    });
    return true;
  } finally {
    from.release();
    to.release();
  }
}

const dayFormat = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { dateStyle: "long" }).format(date),
};
const timeFormat = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { timeStyle: "short" }).format(date),
};

/** Values of the template variables now, for a page of that title. */
export function templateVariables(title: string, now = new Date()): TemplateVariables {
  return {
    date: dayFormat.format(now),
    time: timeFormat.format(now),
    title,
    author: templateAuthor(),
  };
}

/**
 * The content of a template ready to use (ADR 0026): its parents' content in place of
 * `{{PARENT}}`, variables filled. The caller releases nothing: documents are held here.
 */
async function renderedTemplate(root: Y.Doc, templateId: string, title: string): Promise<Y.Doc> {
  const tree = readTree(root);
  const chain = templateChain(tree, templateId);
  const held = await Promise.all(chain.map((id) => holdDocument(id)));
  try {
    const docs = new Map(chain.map((id, i) => [id, held[i]?.doc]));
    return renderTemplate(
      templateId,
      (id) => docs.get(id)?.getXmlFragment(CONTENT) ?? null,
      (id) => (chain.includes(id) ? (tree.get(id)?.templateParent ?? null) : null),
      templateVariables(title),
      CONTENT,
    );
  } finally {
    for (const document of held) document.release();
  }
}

/** The content of a template as ProseMirror JSON, to insert it in a page (slash menu). */
export async function templateContentJSON(
  root: Y.Doc,
  templateId: string,
  title: string,
): Promise<BlockNode[]> {
  const rendered = await renderedTemplate(root, templateId, title);
  const json = yXmlFragmentToProsemirrorJSON(rendered.getXmlFragment(CONTENT)) as BlockNode;
  return [...(json.content ?? [])];
}

/** The templates for the slash menu of a page (#19): same object while the tree lasts. */
export function useTemplateHost(pageId: string): TemplateHost | null {
  const { doc, tree } = useWorkspace();
  const current = useRef(tree);
  current.current = tree;
  return useMemo(() => {
    if (!doc) return null;
    return {
      list: () =>
        current.current.templates
          .filter((t) => t.id !== pageId)
          .map((t) => ({ id: t.id, title: pageLabel(t.title) })),
      content: (id: string) =>
        templateContentJSON(doc, id, current.current.get(pageId)?.title ?? ""),
    };
  }, [doc, pageId]);
}

/** What applying a template does with a page that already has content. */
export type ApplyMode = "replace" | "append" | "keep";

/** Writes the rendered content of a template in a page. False: kept as it was. */
async function writeTemplate(
  root: Y.Doc,
  templateId: string,
  pageId: string,
  mode: ApplyMode,
): Promise<boolean> {
  const title = readTree(root).get(pageId)?.title ?? "";
  const rendered = await renderedTemplate(root, templateId, title);
  const blocks = rendered.getXmlFragment(CONTENT).toArray() as Array<Y.XmlElement | Y.XmlText>;
  if (blocks.length === 0) return true;
  const target = await holdDocument(pageId);
  try {
    const fragment = target.doc.getXmlFragment(CONTENT);
    const empty = isContentEmpty(target.doc, CONTENT);
    if (!empty && mode === "keep") return false;
    target.doc.transact(() => {
      if (empty || mode === "replace") {
        if (fragment.length > 0) fragment.delete(0, fragment.length);
      }
      fragment.insert(
        fragment.length,
        blocks.map((block) => block.clone()),
      );
    });
    return true;
  } finally {
    target.release();
  }
}

/**
 * Writes the content of a template in a page just created from it (journal, #70); a
 * failure is reported, the page stays.
 */
export async function fillFromTemplate(
  root: Y.Doc,
  templateId: string,
  pageId: string,
): Promise<void> {
  try {
    await writeTemplate(root, templateId, pageId, "keep");
  } catch (error) {
    notify(
      t("Template content not copied: {{error}}", {
        error: error instanceof Error ? error.message : error,
      }),
      "error",
    );
  }
}

/**
 * A new row of a database (#19): from `templateId`, or by default from the database's
 * default row template; its content follows once copied.
 */
export function newRow(
  root: Y.Doc,
  db: Y.Doc,
  databaseId: string,
  templateId?: string | null,
): string {
  const tree = readTree(root);
  const wanted =
    templateId === undefined ? (tree.get(databaseId)?.defaultTemplate ?? null) : templateId;
  // A database showing a template (#347): its block at the top of every new row.
  const block = contentTemplateOf(tree, databaseId) !== null;
  if (wanted === null || !tree.rowTemplates(databaseId).some((t) => t.id === wanted)) {
    const id = createRow(root, db, databaseId);
    if (block) void addTemplateBlock([id]).catch(() => undefined);
    return id;
  }
  const id = createRowFromTemplate(root, db, databaseId, wanted);
  void writeTemplate(root, wanted, id, "keep")
    .then(() => (block ? addTemplateBlock([id]) : 0))
    .catch((error: unknown) =>
      notify(
        t("Template content not copied: {{error}}", {
          error: error instanceof Error ? error.message : error,
        }),
        "error",
      ),
    );
  return id;
}

/** Next to "New row": row templates of the database, and its default one. */
export function RowTemplatesMenu({
  root,
  db,
  databaseId,
  onRow,
}: {
  root: Y.Doc;
  db: Y.Doc;
  databaseId: string;
  /** A row made from a template. */
  onRow: (id: string) => void;
}) {
  const { tree } = useWorkspace();
  const templates = tree.rowTemplates(databaseId);
  const current = tree.get(databaseId)?.defaultTemplate ?? null;
  const shown = contentTemplateOf(tree, databaseId);
  const actions = useRowTemplateDialog(root);
  return (
    <>
      <Menu>
        <MenuTrigger asChild>
          <button
            type="button"
            aria-label={t("Row templates")}
            title={t("Row templates")}
            className="flex h-8 items-center rounded-md px-1.5 text-fg-faint hover:bg-bg-hover hover:text-fg"
          >
            <ChevronDown className="size-3.5" />
          </button>
        </MenuTrigger>
        <MenuContent align="start">
          {templates.map((template) => (
            <MenuItem
              key={template.id}
              icon={FilePlus}
              onSelect={() => onRow(newRow(root, db, databaseId, template.id))}
            >
              {pageLabel(template.title)}
            </MenuItem>
          ))}
          {templates.length > 0 && <MenuSeparator />}
          <MenuItem
            icon={LayoutTemplate}
            onSelect={() => {
              const id = createRowTemplate(root, db, databaseId);
              requestTitleFocus(id);
              navigateToPage(id);
            }}
          >
            {t("New row template")}
          </MenuItem>
          {templates.length > 0 && (
            <>
              {/* Each template can be opened, renamed, duplicated or deleted (#433). */}
              <MenuSub>
                <MenuSubTrigger icon={FilePen}>{t("Manage the templates")}</MenuSubTrigger>
                <MenuSubContent aria-label={t("Manage the templates")}>
                  {templates.map((template) => (
                    <MenuSub key={template.id}>
                      <MenuSubTrigger icon={LayoutTemplate}>
                        {pageLabel(template.title)}
                      </MenuSubTrigger>
                      <MenuSubContent aria-label={pageLabel(template.title)}>
                        <MenuItem icon={FilePen} onSelect={() => navigateToPage(template.id)}>
                          {t("Edit")}
                        </MenuItem>
                        <MenuItem icon={Pencil} onSelect={() => actions.rename(template)}>
                          {t("Rename…")}
                        </MenuItem>
                        <MenuItem
                          icon={Copy}
                          onSelect={() => void duplicateRowTemplate(root, template.id)}
                        >
                          {t("Duplicate")}
                        </MenuItem>
                        <MenuItem icon={Trash2} onSelect={() => actions.remove(template)}>
                          {t("Delete")}
                        </MenuItem>
                      </MenuSubContent>
                    </MenuSub>
                  ))}
                </MenuSubContent>
              </MenuSub>
              <MenuSeparator />
              <MenuLabel>{t("Template of new rows")}</MenuLabel>
              <MenuRadioGroup
                value={current ?? ""}
                onValueChange={(value) =>
                  setDefaultTemplate(root, databaseId, value === "" ? null : value)
                }
              >
                <MenuRadioItem value="">{t("None")}</MenuRadioItem>
                {templates.map((template) => (
                  <MenuRadioItem key={template.id} value={template.id}>
                    {pageLabel(template.title)}
                  </MenuRadioItem>
                ))}
              </MenuRadioGroup>
              <MenuSeparator />
              <MenuLabel>{t("Template content of rows")}</MenuLabel>
              <MenuRadioGroup
                value={shown ?? ""}
                onValueChange={(value) =>
                  setContentTemplate(root, databaseId, value === "" ? null : value)
                }
              >
                <MenuRadioItem value="">{t("None")}</MenuRadioItem>
                {templates.map((template) => (
                  <MenuRadioItem key={template.id} value={template.id}>
                    {pageLabel(template.title)}
                  </MenuRadioItem>
                ))}
              </MenuRadioGroup>
              {shown !== null && (
                <MenuItem
                  icon={LayoutTemplate}
                  onSelect={() => {
                    const rows = databaseRows(tree, databaseId)
                      .filter((row) => !row.isTemplate)
                      .map((row) => row.id);
                    void addTemplateBlock(rows).then(
                      (count) =>
                        notify(
                          count === 0
                            ? t("Every row already has the block.")
                            : t("Block added to {{count}} rows.", { count }),
                        ),
                      () => notify(t("The block could not be added to every row."), "error"),
                    );
                  }}
                >
                  {t("Add the block to all rows")}
                </MenuItem>
              )}
            </>
          )}
        </MenuContent>
      </Menu>
      <RowTemplateDialogs root={root} dialog={actions.dialog} onClose={actions.close} />
    </>
  );
}

/** Creates a page from a template under `parent`, copies its content, then opens it. */
export async function createFromTemplateAndOpen(
  root: Y.Doc,
  templateId: string,
  parent: string | null,
): Promise<void> {
  const id = createFromTemplate(root, templateId, { parent });
  // A template title with variables names the page ("Meeting of {{date}}").
  const templateTitle = readTree(root).get(templateId)?.title ?? "";
  const title = templateTitle.includes("{{") ? fillText(templateTitle, templateVariables("")) : "";
  if (title) titleText(root, id)?.insert(0, title);
  if (parent !== null) setExpanded(parent, true);
  await fillFromTemplate(root, templateId, id);
  if (!title) requestTitleFocus(id);
  navigateToPage(id);
}

/** A new template made from a page (attributes and content), opened. */
export async function saveAsTemplate(root: Y.Doc, pageId: string): Promise<void> {
  const title = pageLabel(readTree(root).get(pageId)?.title ?? "");
  const id = templateFromPage(root, pageId, title);
  try {
    await copyContent(pageId, id);
  } catch (error) {
    notify(
      t("Content not copied: {{error}}", { error: error instanceof Error ? error.message : error }),
      "error",
    );
  }
  notify(t("Template “{{title}}” created.", { title }));
  navigateToPage(id);
}

/**
 * Applies a template to a page: missing properties added (the template's and its
 * parents'), content written as `mode` says when the page already has some.
 */
export async function applyTemplate(
  root: Y.Doc,
  templateId: string,
  pageId: string,
  mode: ApplyMode = "keep",
) {
  copyTemplateChain(root, readTree(root), templateId, pageId, true);
  let copied = true;
  try {
    copied = await writeTemplate(root, templateId, pageId, mode);
  } catch {
    copied = false;
  }
  notify(
    copied
      ? t("Template applied.")
      : t("Template applied to the properties; the page content, already filled, is kept."),
  );
}

function TemplateItem({ template, onUse }: { template: PageRecord; onUse: () => void }) {
  const count = Object.keys(template.props).length;
  return (
    <>
      <button
        type="button"
        onClick={() => navigateToPage(template.id)}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 py-1 text-left hover:bg-bg-hover"
      >
        <ItemIcon item={template} className="shrink-0 text-fg-faint" />
        <span className="truncate font-medium">{pageLabel(template.title)}</span>
        <span className="ml-auto shrink-0 text-[12px] text-fg-muted">
          {count === 0
            ? t("no properties")
            : count === 1
              ? t("1 property")
              : t("{{count}} properties", { count })}
        </span>
      </button>
      <Button size="sm" onClick={onUse}>
        <FilePlus className="size-3.5" />
        {t("New page")}
      </Button>
    </>
  );
}

/** Templates under their parent template (#32), each level sorted by title. */
export function templateRows(tree: TreeSnapshot): Array<{ template: PageRecord; depth: number }> {
  const known = new Set(tree.templates.map((t) => t.id));
  const children = new Map<string | null, PageRecord[]>();
  for (const template of tree.templates) {
    const parent =
      template.templateParent !== null && known.has(template.templateParent)
        ? template.templateParent
        : null;
    children.set(parent, [...(children.get(parent) ?? []), template]);
  }
  const rows: Array<{ template: PageRecord; depth: number }> = [];
  const seen = new Set<string>();
  const walk = (parent: string | null, depth: number) => {
    for (const template of children.get(parent) ?? []) {
      if (seen.has(template.id)) continue;
      seen.add(template.id);
      rows.push({ template, depth });
      walk(template.id, depth + 1);
    }
  };
  walk(null, 0);
  // A cycle leaves templates unreached: listed at the top level.
  for (const template of tree.templates) {
    if (!seen.has(template.id)) rows.push({ template, depth: 0 });
  }
  return rows;
}

/** On a template: its parent template, and how its content uses it (#32). */
export function TemplateParentBar({
  root,
  templateId,
  editable,
}: {
  root: Y.Doc;
  templateId: string;
  editable: boolean;
}) {
  const { tree } = useWorkspace();
  const record = tree.get(templateId);
  if (!record) return null;
  const chainOf = (id: string) => templateChain(tree, id);
  // A row template (#432) inherits from a workspace template or another row template of
  // its database; a workspace template, from another workspace template.
  const database =
    record.parent !== null && tree.get(record.parent)?.kind === "database" ? record.parent : null;
  const candidates = database
    ? [...tree.templates, ...tree.rowTemplates(database)]
    : tree.templates;
  const choices = candidates.filter(
    (t) => t.id !== templateId && !chainOf(t.id).includes(templateId),
  );
  const parent = record.templateParent ? tree.get(record.templateParent) : undefined;
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2 text-[12px] text-fg-muted print:hidden">
      <label className="flex items-center gap-1.5">
        {t("Inherits from the template")}
        <select
          aria-label={t("Parent template")}
          disabled={!editable}
          value={record.templateParent ?? ""}
          onChange={(event) =>
            setTemplateParent(root, tree, templateId, event.target.value || null)
          }
          className="h-6 rounded-md border border-border bg-bg px-1 text-[12px] outline-none focus:border-accent"
        >
          <option value="">{t("none")}</option>
          {choices.map((t) => (
            <option key={t.id} value={t.id}>
              {pageLabel(t.title)}
            </option>
          ))}
        </select>
      </label>
      <span className="text-fg-faint">
        {parent
          ? database
            ? t(
                "New rows take its properties named like a column; “{{macro}}” alone on a line takes its content.",
                { macro: "{{PARENT}}" },
              )
            : t("Its properties are taken; “{{macro}}” alone on a line takes its content.", {
                macro: "{{PARENT}}",
              })
          : t("Variables: {{list}}.", { list: "{{date}}, {{time}}, {{title}}, {{author}}" })}
      </span>
    </div>
  );
}

/** Under the content of an empty page: start it from a template (#19). */
export function TemplateStarter({
  root,
  pageId,
  onMore,
}: {
  root: Y.Doc;
  pageId: string;
  onMore: () => void;
}) {
  const { tree } = useWorkspace();
  const [busy, setBusy] = useState(false);
  if (tree.templates.length === 0) return null;
  const shown = tree.templates.slice(0, 5);
  return (
    <section
      aria-label={t("Start from a template")}
      className="mt-4 flex flex-wrap items-center gap-1.5 text-[13px] text-fg-muted print:hidden"
    >
      <span>{t("Start from a template:")}</span>
      {shown.map((template) => (
        <button
          key={template.id}
          type="button"
          disabled={busy}
          className="inline-flex h-7 items-center gap-1.5 rounded-md border border-border px-2 hover:bg-bg-hover"
          onClick={async () => {
            setBusy(true);
            await applyTemplate(root, template.id, pageId, "replace");
            setBusy(false);
          }}
        >
          <ItemIcon item={template} className="size-3.5 text-fg-faint" />
          {pageLabel(template.title)}
        </button>
      ))}
      {tree.templates.length > shown.length && (
        <button
          type="button"
          className="rounded-md px-1.5 py-0.5 text-accent hover:bg-bg-hover"
          onClick={onMore}
        >
          {t("All templates…")}
        </button>
      )}
    </section>
  );
}

function RowTemplatesSection({ root, canWrite }: { root: Y.Doc; canWrite: boolean }) {
  const { tree } = useWorkspace();
  const actions = useRowTemplateDialog(root);
  const groups = rowTemplateGroups(tree);
  if (groups.length === 0) return null;
  return (
    <section aria-label={t("Row templates")} className="mt-10">
      <h2 className="mb-1 text-[18px] font-semibold">{t("Row templates")}</h2>
      <p className="mb-4 text-fg-muted">
        {t("The templates of the rows of each database, offered next to “New row”.")}
      </p>
      {groups.map(({ database, templates }) => (
        <div key={database.id} className="mb-5">
          <h3 className="mb-1 flex items-center gap-1.5 text-[13px] font-medium text-fg-muted">
            <ItemIcon item={database} className="text-fg-faint" />
            <button
              type="button"
              className="hover:underline"
              onClick={() => navigateToPage(database.id)}
            >
              {pageLabel(database.title)}
            </button>
          </h3>
          <ul
            // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
            role="list"
            aria-label={t("Row templates of {{name}}", { name: pageLabel(database.title) })}
            className="flex flex-col border-t border-border"
          >
            {templates.map((template) => {
              const name = pageLabel(template.title);
              return (
                <li
                  key={template.id}
                  data-row-template={name}
                  className="flex items-center gap-1 border-b border-border py-1.5"
                >
                  <button
                    type="button"
                    onClick={() => navigateToPage(template.id)}
                    className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 py-1 text-left hover:bg-bg-hover"
                  >
                    <ItemIcon item={template} className="shrink-0 text-fg-faint" />
                    <span className="truncate font-medium">{name}</span>
                  </button>
                  {canWrite && (
                    <>
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label={t("Edit {{name}}", { name })}
                        title={t("Edit")}
                        onClick={() => navigateToPage(template.id)}
                      >
                        <FilePen className="size-4" />
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label={t("Rename {{name}}", { name })}
                        title={t("Rename…")}
                        onClick={() => actions.rename(template)}
                      >
                        <Pencil className="size-4" />
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label={t("Duplicate {{name}}", { name })}
                        title={t("Duplicate")}
                        onClick={() => void duplicateRowTemplate(root, template.id)}
                      >
                        <Copy className="size-4" />
                      </Button>
                      <Button
                        size="icon"
                        variant="ghost"
                        aria-label={t("Move {{name}} to the trash", { name })}
                        title={t("Delete")}
                        onClick={() => actions.remove(template)}
                      >
                        <Trash2 className="size-4" />
                      </Button>
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      <RowTemplateDialogs root={root} dialog={actions.dialog} onClose={actions.close} />
    </section>
  );
}

export function TemplatesView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, settled, canWrite } = useWorkspace();
  useDocumentTitle(t("Templates"));
  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: "templates", label: t("Templates") }]}
        synced={settled}
      />
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-2 flex flex-wrap items-center gap-3">
            <h1 className="text-[32px] leading-tight font-semibold tracking-tight">
              {t("Templates")}
            </h1>
            {doc && canWrite && (
              <Button
                size="sm"
                className="ml-auto"
                onClick={() => {
                  const id = createTemplate(doc);
                  requestTitleFocus(id);
                  navigateToPage(id);
                }}
              >
                <Plus className="size-3.5" />
                {t("New template")}
              </Button>
            )}
          </div>
          <p className="mb-6 text-fg-muted">
            {t(
              "A page made from a template receives a copy: content, properties, tags, icon and cover.",
            )}
          </p>
          {tree.templates.length === 0 ? (
            <p className="text-fg-muted">
              {t("No template. Create one here, or from the menu of a page (“Save as template”).")}
            </p>
          ) : (
            <ul
              // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
              role="list"
              aria-label={t("Templates")}
              className="flex flex-col border-t border-border"
            >
              {templateRows(tree).map(({ template, depth }) => (
                <li
                  key={template.id}
                  data-template={pageLabel(template.title)}
                  className="flex items-center gap-2 border-b border-border py-1.5"
                  style={{ paddingLeft: depth * 20 }}
                >
                  <TemplateItem
                    template={template}
                    onUse={() => doc && void createFromTemplateAndOpen(doc, template.id, null)}
                  />
                  {doc && canWrite && (
                    <Button
                      size="icon"
                      variant="ghost"
                      aria-label={t("Move {{name}} to the trash", {
                        name: pageLabel(template.title),
                      })}
                      onClick={() => trashPage(doc, template.id)}
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {doc && <RowTemplatesSection root={doc} canWrite={canWrite} />}
        </div>
      </main>
    </>
  );
}

/** "Apply a template…" from the page menu. */
export function ApplyTemplateDialog({
  root,
  pageId,
  open,
  onOpenChange,
}: {
  root: Y.Doc;
  pageId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { tree } = useWorkspace();
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<ApplyMode>("append");
  if (!open) return null;
  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title={t("Apply a template")}
      description={t(
        "Missing properties are added, those of the page keep their value. An empty page receives the content of the template.",
      )}
    >
      <fieldset className="mb-3 flex flex-col gap-1 text-[13px]">
        <legend className="mb-1 text-fg-muted">{t("If the page already has content:")}</legend>
        {(
          [
            ["append", t("Add the template content at the end")],
            ["replace", t("Replace the page content")],
            ["keep", t("Keep the page content (properties only)")],
          ] as const
        ).map(([value, text]) => (
          <label key={value} className="flex items-center gap-2">
            <input
              type="radio"
              name="apply-mode"
              value={value}
              checked={mode === value}
              onChange={() => setMode(value)}
            />
            {text}
          </label>
        ))}
      </fieldset>
      {tree.templates.length === 0 ? (
        <p className="text-fg-muted">{t("No template in this workspace.")}</p>
      ) : (
        // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
        <ul role="list" aria-label={t("Templates")} className="flex flex-col">
          {tree.templates.map((template) => (
            <li key={template.id}>
              <button
                type="button"
                disabled={busy}
                className="flex h-8 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-bg-hover"
                onClick={async () => {
                  setBusy(true);
                  await applyTemplate(root, template.id, pageId, mode);
                  setBusy(false);
                  onOpenChange(false);
                }}
              >
                <ItemIcon item={template} className="shrink-0 text-fg-faint" />
                <span className="truncate">{pageLabel(template.title)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}
