/**
 * Barre de mise en forme qui apparaît sur une sélection de texte.
 */
import type { Editor } from "@tiptap/core";
import { useEditorState } from "@tiptap/react";
import { BubbleMenu } from "@tiptap/react/menus";
import { Link2, Link2Off } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ToolbarItem } from "./contract.ts";

/** Adresse acceptée pour un lien ; les schémas exécutables (javascript:…) sont refusés. */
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
        placeholder="Coller ou saisir un lien"
        aria-label="Adresse du lien"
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
        OK
      </button>
    </form>
  );
}

export function BubbleToolbar({
  editor,
  items,
}: {
  editor: Editor;
  items: readonly ToolbarItem[];
}) {
  const [editingLink, setEditingLink] = useState(false);
  const [panel, setPanel] = useState<ToolbarItem | null>(null);
  const hasLink = editor.schema.marks.link !== undefined;
  const state = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      active: items.map((item) => item.isActive(e)),
      link: hasLink && e.isActive("link"),
    }),
    equalityFn: (a, b) =>
      b !== null && a.link === b.link && a.active.every((v, i) => v === b.active[i]),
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
        if ("node" in s.selection) return false; // bloc entier sélectionné (poignée)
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
        <div className="trameo-bubble-row" role="toolbar" aria-label="Mise en forme">
          {items.map((item, index) => {
            const Icon = item.icon;
            const label = item.shortcut
              ? `${item.title} (${item.shortcut.replace("Mod", "Ctrl")})`
              : item.title;
            return (
              <button
                key={item.id}
                type="button"
                className="trameo-bubble-button"
                aria-label={item.title}
                aria-pressed={state?.active[index] ?? false}
                title={label}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => (item.panel ? setPanel(item) : item.run(editor))}
              >
                <Icon size={16} strokeWidth={2} />
              </button>
            );
          })}
          {hasLink && (
            <>
              <span className="trameo-bubble-separator" />
              <button
                type="button"
                className="trameo-bubble-button"
                aria-label="Lien"
                aria-pressed={state?.link ?? false}
                title="Lien"
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => setEditingLink(true)}
              >
                <Link2 size={16} strokeWidth={2} />
              </button>
              {state?.link && (
                <button
                  type="button"
                  className="trameo-bubble-button"
                  aria-label="Retirer le lien"
                  title="Retirer le lien"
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
