import { replaceText } from "@trameo/workspace";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import * as Y from "yjs";
import { t } from "./i18n.ts";

/**
 * Page title bound to a `Y.Text`: each keystroke becomes a minimal change, and the other
 * devices' changes arrive without moving the caret.
 */
export function TitleInput({
  text,
  autoFocus,
  onFocused,
  readOnly = false,
  placeholder = t("Untitled"),
  label = t("Page title"),
  onSubmit,
}: {
  text: Y.Text;
  autoFocus: boolean;
  /** Called once `autoFocus` has put the focus in the title. */
  onFocused?: () => void;
  readOnly?: boolean;
  placeholder?: string;
  label?: string;
  /** Enter or down arrow at the end of the title: move to the content. */
  onSubmit: () => void;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [value, setValue] = useState(() => text.toString());
  // Selection expressed as Yjs relative positions, stable against remote changes.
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

  const focused = useRef(onFocused);
  focused.current = onFocused;
  useEffect(() => {
    if (!autoFocus || !ref.current) return;
    ref.current.focus();
    if (document.activeElement === ref.current) focused.current?.();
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
        // A title fits on one line: pasted line breaks become spaces.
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
