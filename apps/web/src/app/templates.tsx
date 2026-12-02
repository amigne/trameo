/**
 * Templates (ADR 0017, slice 3; #19): the "Modèles" page, pages created from a template,
 * a template made from a page, a template applied to a page. Attributes are copied in the
 * root document (`@trameo/workspace`); the content is copied here, document to document.
 */
import { Button, Dialog } from "@trameo/ui";
import {
  copyTemplateAttributes,
  createFromTemplate,
  createTemplate,
  isContentEmpty,
  type PageRecord,
  readTree,
  templateFromPage,
  trashPage,
} from "@trameo/workspace";
import { FilePlus, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import type * as Y from "yjs";
import { Header } from "./Header.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { navigateToPage } from "./navigation.ts";
import { holdDocument } from "./sync.ts";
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

/** Creates a page from a template under `parent`, copies its content, then opens it. */
export async function createFromTemplateAndOpen(
  root: Y.Doc,
  templateId: string,
  parent: string | null,
): Promise<void> {
  const id = createFromTemplate(root, templateId, { parent });
  if (parent !== null) setExpanded(parent, true);
  try {
    await copyContent(templateId, id);
  } catch (error) {
    notify(
      `Contenu du modèle non copié : ${error instanceof Error ? error.message : error}`,
      "error",
    );
  }
  requestTitleFocus(id);
  navigateToPage(id);
}

/** A new template made from a page (attributes and content), opened. */
export async function saveAsTemplate(root: Y.Doc, pageId: string): Promise<void> {
  const title = pageLabel(readTree(root).get(pageId)?.title ?? "");
  const id = templateFromPage(root, pageId, title);
  try {
    await copyContent(pageId, id);
  } catch (error) {
    notify(`Contenu non copié : ${error instanceof Error ? error.message : error}`, "error");
  }
  notify(`Modèle « ${title} » créé.`);
  navigateToPage(id);
}

/** Applies a template to a page: attributes merged, content copied if the page is empty. */
export async function applyTemplate(root: Y.Doc, templateId: string, pageId: string) {
  copyTemplateAttributes(root, templateId, pageId, true);
  let copied = true;
  try {
    copied = await copyContent(templateId, pageId);
  } catch {
    copied = false;
  }
  notify(
    copied
      ? "Modèle appliqué."
      : "Modèle appliqué aux propriétés ; le contenu de la page, déjà rempli, est gardé.",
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
          {count === 0 ? "sans propriété" : count === 1 ? "1 propriété" : `${count} propriétés`}
        </span>
      </button>
      <Button size="sm" onClick={onUse}>
        <FilePlus className="size-3.5" />
        Nouvelle page
      </Button>
    </>
  );
}

export function TemplatesView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, settled, canWrite } = useWorkspace();
  useEffect(() => {
    document.title = "Modèles · Trameo";
  }, []);
  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: "templates", label: "Modèles" }]}
        synced={settled}
      />
      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <div className="mb-2 flex flex-wrap items-center gap-3">
            <h1 className="text-[32px] leading-tight font-semibold tracking-tight">Modèles</h1>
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
                Nouveau modèle
              </Button>
            )}
          </div>
          <p className="mb-6 text-fg-muted">
            Une page créée depuis un modèle en reçoit une copie : contenu, propriétés, tags, icône
            et couverture.
          </p>
          {tree.templates.length === 0 ? (
            <p className="text-fg-muted">
              Aucun modèle. Créez-en un ici, ou depuis le menu d'une page (« Enregistrer comme
              modèle »).
            </p>
          ) : (
            // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
            <ul role="list" aria-label="Modèles" className="flex flex-col border-t border-border">
              {tree.templates.map((template) => (
                <li
                  key={template.id}
                  data-template={pageLabel(template.title)}
                  className="flex items-center gap-2 border-b border-border py-1.5"
                >
                  <TemplateItem
                    template={template}
                    onUse={() => doc && void createFromTemplateAndOpen(doc, template.id, null)}
                  />
                  {doc && canWrite && (
                    <Button
                      size="icon"
                      variant="ghost"
                      aria-label={`Mettre ${pageLabel(template.title)} à la corbeille`}
                      onClick={() => trashPage(doc, template.id)}
                    >
                      <Trash2 className="size-4" />
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </main>
    </>
  );
}

/** "Appliquer un modèle…" from the page menu. */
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
  if (!open) return null;
  return (
    <Dialog
      open
      onOpenChange={onOpenChange}
      title="Appliquer un modèle"
      description="Les propriétés manquantes sont ajoutées, celles de la page gardent leur valeur. Le contenu n'est copié que dans une page vide."
    >
      {tree.templates.length === 0 ? (
        <p className="text-fg-muted">Aucun modèle dans cet espace.</p>
      ) : (
        // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
        <ul role="list" aria-label="Modèles" className="flex flex-col">
          {tree.templates.map((template) => (
            <li key={template.id}>
              <button
                type="button"
                disabled={busy}
                className="flex h-8 w-full items-center gap-2 rounded-md px-2 text-left hover:bg-bg-hover"
                onClick={async () => {
                  setBusy(true);
                  await applyTemplate(root, template.id, pageId);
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
