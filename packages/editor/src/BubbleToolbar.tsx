/**
 * Formatting bar that appears on a text selection.
 */
import type { Editor } from "@tiptap/core";
import { NodeSelection } from "@tiptap/pm/state";
import { useEditorState } from "@tiptap/react";
import { BubbleMenu } from "@tiptap/react/menus";
import { ExternalLink, Link, Link2, Link2Off, Pencil } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { canHaveBlockId, ensureBlockId } from "./block-ids.ts";
import type { ToolbarItem } from "./contract.ts";
import { shown } from "./entries.ts";
import { t } from "./i18n.ts";
import { closeLinkMenu, LINK_BUBBLE, linkMenuOpen, openHref } from "./links.ts";

/** Address accepted for a link; executable schemes (javascript:…) are refused. */
export function normalizeHref(input: string): string | null {
  const value = input.trim();
  if (!value) return null;
  if (/^(https?:|mailto:|tel:)/i.test(value) || value.startsWith("/") || value.startsWith("#"))
    return value;
  if (/^[a-z][a-z0-9+.-]*:/i.test(value)) return null;
  return `https://${value}`;
}

function LinkEditor({ editor, onClose }: { editor: Editor; onClose: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState(() => String(editor.getAttributes("link").href ?? ""));
  const [invalid, setInvalid] = useState(false);
  useEffect(() => input.current?.focus(), []);

  const apply = () => {
    if (value.trim() === "") {
      editor.chain().focus().extendMarkRange("link").unsetMark("link").run();
      onClose();
      return;
    }
    const href = normalizeHref(value);
    if (!href) {
      setInvalid(true);
      return;
    }
    editor.chain().focus().extendMarkRange("link").setMark("link", { href }).run();
    onClose();
  };

  return (
    <form
      className="trameo-bubble-link"
      onSubmit={(event) => {
        event.preventDefault();
        apply();
      }}
    >
      <input
        ref={input}
        className="trameo-bubble-input"
        type="text"
        inputMode="url"
        value={value}
        placeholder={t("Paste or type a link")}
        aria-label={t("Link address")}
        aria-invalid={invalid}
        onChange={(event) => {
          setValue(event.target.value);
          setInvalid(false);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            editor.commands.focus();
            onClose();
          }
        }}
      />
      <button type="submit" className="trameo-bubble-button">
        {t("OK")}
      </button>
    </form>
  );
}

/** True if the button is shown for this selection (text, or whole blocks). */
function offered(item: ToolbarItem, editor: Editor, blocks: boolean): boolean {
  if (blocks && !item.blocks) return false;
  return item.isAvailable?.(editor) ?? true;
}

/** The block selected with its handle, if it can be linked to (#61). */
function linkableBlock(editor: Editor): number | null {
  const { selection } = editor.state;
  if (!(selection instanceof NodeSelection)) return null;
  return canHaveBlockId(selection.node) ? selection.from : null;
}

export function BubbleToolbar({
  editor,
  items,
  copyBlockLink = null,
}: {
  editor: Editor;
  items: readonly ToolbarItem[];
  /** Copies the link of a block, given its identifier (#61). Null: no such action. */
  copyBlockLink?: ((blockId: string) => void) | null;
}) {
  const [editingLink, setEditingLink] = useState(false);
  const [panel, setPanel] = useState<ToolbarItem | null>(null);
  const hasLink = editor.schema.marks.link !== undefined;
  const state = useEditorState({
    editor,
    selector: ({ editor: e }) => {
      const blocks = "node" in e.state.selection;
      return {
        blocks,
        shown: items.map((item) => offered(item, e, blocks)),
        active: items.map((item) => item.isActive(e)),
        link: hasLink && !blocks && e.isActive("link"),
        linkable: copyBlockLink !== null && linkableBlock(e) !== null,
      };
    },
    equalityFn: (a, b) =>
      b !== null &&
      a.blocks === b.blocks &&
      a.link === b.link &&
      a.linkable === b.linkable &&
      a.shown.every((v, i) => v === b.shown[i]) &&
      a.active.every((v, i) => v === b.active[i]),
  });

  return (
    <BubbleMenu
      editor={editor}
      className="trameo-bubble"
      options={{
        placement: "top",
        offset: 8,
        onHide: () => {
          setEditingLink(false);
          setPanel(null);
        },
      }}
      shouldShow={({ editor: e, state: s, from, to }) => {
        if (!e.isEditable || from === to) return false;
        // Whole block selected (handle): only the actions on blocks.
        if ("node" in s.selection)
          return (
            (copyBlockLink !== null && linkableBlock(e) !== null) ||
            items.some((item) => offered(item, e, true))
          );
        const parent = s.doc.resolve(from).parent;
        return (
          parent.isTextblock &&
          parent.type.spec.code !== true &&
          s.doc.textBetween(from, to).length > 0
        );
      }}
    >
      {editingLink ? (
        <LinkEditor editor={editor} onClose={() => setEditingLink(false)} />
      ) : panel?.panel ? (
        <panel.panel editor={editor} close={() => setPanel(null)} />
      ) : (
        <div className="trameo-bubble-row" role="toolbar" aria-label={t("Formatting")}>
          {items.map((item, index) => {
            if (!(state?.shown[index] ?? offered(item, editor, false))) return null;
            const Icon = item.icon;
            const title = shown(item, item.title);
            const label = item.shortcut
              ? `${title} (${item.shortcut.replace("Mod", "Ctrl")})`
              : title;
            return (
              <button
                key={item.id}
                type="button"
                className="trameo-bubble-button"
                aria-label={title}
                aria-pressed={state?.active[index] ?? false}
                title={label}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => (item.panel ? setPanel(item) : item.run(editor))}
              >
                <Icon size={16} strokeWidth={2} />
              </button>
            );
          })}
          {state?.linkable && copyBlockLink && (
            <button
              type="button"
              className="trameo-bubble-button"
              aria-label={t("Copy link to block")}
              title={t("Copy link to block")}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => {
                const pos = linkableBlock(editor);
                const id = pos === null ? null : ensureBlockId(editor, pos);
                if (id) copyBlockLink(id);
              }}
            >
              <Link size={16} strokeWidth={2} />
            </button>
          )}
          {hasLink && !state?.blocks && (
            <>
              <span className="trameo-bubble-separator" />
              <button
                type="button"
                className="trameo-bubble-button"
                aria-label={t("Link")}
                aria-pressed={state?.link ?? false}
                title={t("Link")}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => setEditingLink(true)}
              >
                <Link2 size={16} strokeWidth={2} />
              </button>
              {state?.link && (
                <button
                  type="button"
                  className="trameo-bubble-button"
                  aria-label={t("Remove the link")}
                  title={t("Remove the link")}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() =>
                    editor.chain().focus().extendMarkRange("link").unsetMark("link").run()
                  }
                >
                  <Link2Off size={16} strokeWidth={2} />
                </button>
              )}
            </>
          )}
        </div>
      )}
    </BubbleMenu>
  );
}

/**
 * Link toolbox, opened by a right click on a link: the address (opens it), edit and
 * remove. It closes when the cursor leaves the link.
 */
export function LinkBubble({ editor }: { editor: Editor }) {
  const [editing, setEditing] = useState(false);
  const href = useEditorState({
    editor,
    selector: ({ editor: e }) =>
      e.isActive("link") ? String(e.getAttributes("link").href ?? "") : "",
  });
  if (editor.schema.marks.link === undefined) return null;
  return (
    <BubbleMenu
      editor={editor}
      pluginKey={LINK_BUBBLE}
      className="trameo-bubble"
      options={{
        placement: "bottom",
        offset: 6,
        onHide: () => {
          setEditing(false);
          closeLinkMenu(editor);
        },
      }}
      shouldShow={({ editor: e, from, to }) =>
        e.isEditable && from === to && e.isActive("link") && linkMenuOpen(e)
      }
    >
      {editing ? (
        <LinkEditor editor={editor} onClose={() => setEditing(false)} />
      ) : (
        <div className="trameo-bubble-row" role="toolbar" aria-label={t("Link")}>
          <a
            href={href}
            className="trameo-link-preview"
            title={href}
            onMouseDown={(event) => event.preventDefault()}
            onClick={(event) => {
              event.preventDefault();
              openHref(href);
            }}
          >
            <ExternalLink size={14} strokeWidth={2} aria-hidden />
            <span>{href.replace(/^https?:\/\//, "").replace(/\/$/, "")}</span>
          </a>
          <span className="trameo-bubble-separator" />
          <button
            type="button"
            className="trameo-bubble-button"
            aria-label={t("Edit the link")}
            title={t("Edit the link")}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => setEditing(true)}
          >
            <Pencil size={16} strokeWidth={2} />
          </button>
          <button
            type="button"
            className="trameo-bubble-button"
            aria-label={t("Remove the link")}
            title={t("Remove the link")}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => editor.chain().focus().extendMarkRange("link").unsetMark("link").run()}
          >
            <Link2Off size={16} strokeWidth={2} />
          </button>
        </div>
      )}
    </BubbleMenu>
  );
}
