import { useEffect, useRef, useState } from "react";
import { t } from "./i18n.ts";

/**
 * Description under the title of a page or a database (#4): saved when leaving the field
 * (Enter or a click away), Escape cancels. Its placeholder shows on hover only.
 */
export function DescriptionInput({
  value,
  editable,
  onChange,
  label = t("Database description"),
}: {
  value: string;
  editable: boolean;
  onChange: (text: string) => void;
  label?: string;
}) {
  const [draft, setDraft] = useState(value);
  const focused = useRef(false);
  const cancelled = useRef(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!focused.current) setDraft(value);
  }, [value]);
  // Grows with its text.
  // biome-ignore lint/correctness/useExhaustiveDependencies: measured again for each text.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);
  if (!editable) {
    return value ? (
      <p className="mb-2 whitespace-pre-wrap text-[14px] text-fg-muted">{value}</p>
    ) : null;
  }
  return (
    <textarea
      ref={ref}
      rows={1}
      value={draft}
      aria-label={label}
      placeholder={t("Add a description…")}
      onFocus={() => {
        focused.current = true;
      }}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={() => {
        focused.current = false;
        if (!cancelled.current && draft !== value) onChange(draft);
        cancelled.current = false;
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault();
          event.currentTarget.blur();
        }
        if (event.key === "Escape") {
          // Leaving the field saves what `draft` still holds at that time, as in #912.
          cancelled.current = true;
          setDraft(value);
          event.currentTarget.blur();
        }
      }}
      className="-mx-1 mb-2 block w-full resize-none overflow-hidden rounded-md border border-transparent bg-transparent px-1 py-0.5 text-[14px] text-fg-muted outline-none placeholder:text-fg-faint placeholder:opacity-0 hover:placeholder:opacity-100 focus:border-accent focus:placeholder:opacity-100"
    />
  );
}
