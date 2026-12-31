/** Other names of a page (#4): found by the search and by `[[` links. */
import { cleanAliases, MAX_ALIAS, MAX_ALIASES } from "@trameo/workspace";
import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { t } from "./i18n.ts";

export function AliasesBar({
  aliases,
  editable,
  adding,
  onAddingChange,
  onChange,
}: {
  aliases: readonly string[];
  editable: boolean;
  /** The input is shown (revealed from the page menu when there is no alias yet). */
  adding: boolean;
  onAddingChange: (adding: boolean) => void;
  onChange: (aliases: string[]) => void;
}) {
  const [draft, setDraft] = useState("");
  const cancelled = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (adding) input.current?.focus();
  }, [adding]);
  if (aliases.length === 0 && !(editable && adding)) return null;

  const commit = () => {
    const next = cleanAliases([...aliases, ...draft.split(/[,;]/)]);
    setDraft("");
    if (next.length !== aliases.length) onChange(next);
  };

  return (
    <div className="mb-3 flex flex-wrap items-center gap-1.5 text-[12px] text-fg-muted">
      <span className="text-fg-faint">{t("Aliases:")}</span>
      <ul aria-label={t("Aliases of the page")} className="contents">
        {aliases.map((alias) => (
          <li
            key={alias}
            className="inline-flex h-6 items-center gap-1 rounded-md bg-bg-subtle px-1.5"
          >
            {alias}
            {editable && (
              <button
                type="button"
                aria-label={t("Remove the alias {{alias}}", { alias })}
                className="rounded text-fg-faint hover:text-fg"
                onClick={() => onChange(aliases.filter((a) => a !== alias))}
              >
                <X className="size-3" />
              </button>
            )}
          </li>
        ))}
      </ul>
      {editable && aliases.length < MAX_ALIASES && (
        <input
          ref={input}
          value={draft}
          maxLength={MAX_ALIAS}
          aria-label={t("New alias")}
          placeholder={aliases.length ? t("Another alias…") : t("Another name for this page…")}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === ",") {
              event.preventDefault();
              commit();
            }
            if (event.key === "Escape") {
              cancelled.current = true;
              setDraft("");
              event.currentTarget.blur();
            }
            if (event.key === "Backspace" && draft === "" && aliases.length > 0) {
              onChange(aliases.slice(0, -1));
            }
          }}
          onBlur={() => {
            if (!cancelled.current && draft.trim()) commit();
            cancelled.current = false;
            onAddingChange(false);
          }}
          className="h-6 min-w-40 flex-1 rounded-md border border-transparent bg-transparent px-1 outline-none placeholder:text-fg-faint focus:border-accent"
        />
      )}
    </div>
  );
}
