import { replaceText } from "@trameo/workspace";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import * as Y from "yjs";

/**
 * Titre de page lié à un `Y.Text` : chaque frappe devient une modification minimale, et
 * les modifications des autres appareils arrivent sans déplacer le curseur.
 */
export function TitleInput({
  text,
  autoFocus,
  readOnly = false,
  placeholder = "Sans titre",
  label = "Titre de la page",
  onSubmit,
}: {
  text: Y.Text;
  autoFocus: boolean;
  readOnly?: boolean;
  placeholder?: string;
  label?: string;
  /** Entrée ou flèche bas en fin de titre : on passe au contenu. */
  onSubmit: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [value, setValue] = useState(() => text.toString());
  // Sélection exprimée en positions relatives Yjs, stables face aux modifications distantes.
  const selection = useRef<{ start: Y.RelativePosition; end: Y.RelativePosition } | null>(null);
  const restore = useRef<{ start: number; end: number } | null>(null);

  const rememberSelection = () => {
    const el = ref.current;
    if (!el || document.activeElement !== el) return;
    selection.current = {
      start: Y.createRelativePositionFromTypeIndex(text, el.selectionStart),
      end: Y.createRelativePositionFromTypeIndex(text, el.selectionEnd),
    };
  };

  useEffect(() => {
    setValue(text.toString());
    const onChange = (_event: Y.YTextEvent, transaction: Y.Transaction) => {
      if (transaction.local) return;
      const saved = selection.current;
      const doc = text.doc;
      if (saved && doc && document.activeElement === ref.current) {
        const start = Y.createAbsolutePositionFromRelativePosition(saved.start, doc)?.index;
        const end = Y.createAbsolutePositionFromRelativePosition(saved.end, doc)?.index;
        if (start !== undefined && end !== undefined) restore.current = { start, end };
      }
      setValue(text.toString());
    };
    text.observe(onChange);
    return () => text.unobserve(onChange);
  }, [text]);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
    if (restore.current) {
      el.setSelectionRange(restore.current.start, restore.current.end);
      restore.current = null;
    }
  });

  useEffect(() => {
    if (autoFocus) ref.current?.focus();
  }, [autoFocus]);

  return (
    <textarea
      ref={ref}
      rows={1}
      value={value}
      placeholder={placeholder}
      aria-label={label}
      readOnly={readOnly}
      spellCheck={!readOnly}
      onChange={(event) => {
        // Un titre tient sur une ligne : les retours à la ligne collés deviennent des espaces.
        const next = event.target.value.replace(/[\r\n]+/g, " ");
        setValue(next);
        replaceText(text, next);
        rememberSelection();
      }}
      onSelect={rememberSelection}
      onKeyDown={(event) => {
        const el = event.currentTarget;
        const atEnd = el.selectionStart === el.value.length && el.selectionEnd === el.value.length;
        if (event.key === "Enter" || (event.key === "ArrowDown" && atEnd)) {
          event.preventDefault();
          onSubmit();
        }
      }}
      className="mb-4 block w-full print:hidden resize-none overflow-hidden bg-transparent text-[32px] leading-tight font-semibold tracking-tight text-fg outline-none placeholder:text-fg-faint"
    />
  );
}
