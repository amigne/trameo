/**
 * Managing the row templates of a database (#433): open, rename, duplicate and delete
 * them, from the "Row templates" menu and from the Templates page.
 */

import { Button, Dialog } from "@trameo/ui";
import { duplicateItem, type PageRecord, replaceText, titleText } from "@trameo/workspace";
import { useId, useState } from "react";
import type * as Y from "yjs";
import { copyDocuments } from "./duplicate.ts";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { deleteRowTemplate, rowTemplateRoles } from "./row-template-model.ts";
import { notify } from "./toasts.tsx";

/** A copy of the template in the same database, its content and values included. */
export async function duplicateRowTemplate(root: Y.Doc, templateId: string): Promise<void> {
  try {
    const duplication = duplicateItem(root, templateId);
    const missed = await copyDocuments(duplication);
    notify(
      missed === 0
        ? t("Duplicated.")
        : t(
            "Duplicated, but some content could not be copied: it is not available on this device.",
          ),
      missed === 0 ? "info" : "error",
    );
  } catch (error) {
    notify(
      t("Not duplicated: {{error}}", { error: error instanceof Error ? error.message : error }),
      "error",
    );
  }
}

export type RowTemplateDialog =
  | { kind: "rename"; template: PageRecord }
  | { kind: "delete"; template: PageRecord }
  | null;

/** Opens the dialogs of the actions: delete asks first only when the template is in use. */
export function useRowTemplateDialog(root: Y.Doc | null) {
  const [dialog, setDialog] = useState<RowTemplateDialog>(null);
  return {
    dialog,
    close: () => setDialog(null),
    rename: (template: PageRecord) => setDialog({ kind: "rename", template }),
    remove: (template: PageRecord) => {
      if (!root) return;
      const roles = rowTemplateRoles(root, template);
      if (roles.newRows || roles.content) setDialog({ kind: "delete", template });
      else deleteRowTemplate(root, template);
    },
  };
}

export function RowTemplateDialogs({
  root,
  dialog,
  onClose,
}: {
  root: Y.Doc;
  dialog: RowTemplateDialog;
  onClose: () => void;
}) {
  return (
    <>
      {dialog?.kind === "rename" && (
        <RenameDialog
          key={dialog.template.id}
          root={root}
          template={dialog.template}
          onClose={onClose}
        />
      )}
      {dialog?.kind === "delete" && (
        <DeleteDialog root={root} template={dialog.template} onClose={onClose} />
      )}
    </>
  );
}

function RenameDialog({
  root,
  template,
  onClose,
}: {
  root: Y.Doc;
  template: PageRecord;
  onClose: () => void;
}) {
  const [title, setTitle] = useState(template.title);
  const id = useId();
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()} title={t("Rename the template")}>
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          const text = titleText(root, template.id);
          if (text) replaceText(text, title.trim());
          onClose();
        }}
      >
        <label htmlFor={id} className="flex flex-col gap-1">
          <span className="text-[12px] text-fg-muted">{t("Template title")}</span>
          <input
            id={id}
            // biome-ignore lint/a11y/noAutofocus: the dialog opens to rename the template.
            autoFocus
            value={title}
            maxLength={500}
            onChange={(event) => setTitle(event.target.value)}
            className="h-8 rounded-md border border-border bg-bg px-2"
          />
        </label>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={onClose}>
            {t("Cancel")}
          </Button>
          <Button type="submit" size="sm">
            {t("Rename")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function DeleteDialog({
  root,
  template,
  onClose,
}: {
  root: Y.Doc;
  template: PageRecord;
  onClose: () => void;
}) {
  const roles = rowTemplateRoles(root, template);
  const name = pageLabel(template.title);
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("Delete the template “{{name}}”?", { name })}
    >
      <div className="flex flex-col gap-3">
        <ul className="list-disc pl-5 text-fg-muted">
          {roles.newRows && (
            <li>{t("It is the template of new rows: new rows will start from no template.")}</li>
          )}
          {roles.content && (
            <li>
              {t(
                "Its content is shown in the rows: they will stop showing it, until the template is restored from the trash.",
              )}
            </li>
          )}
          <li>{t("Rows already made from it keep their content and values.")}</li>
        </ul>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" size="sm" onClick={onClose}>
            {t("Cancel")}
          </Button>
          <Button
            size="sm"
            className="border-danger text-danger"
            onClick={() => {
              deleteRowTemplate(root, template);
              onClose();
            }}
          >
            {t("Move to the trash")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
