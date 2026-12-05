/** Tags: chips, picker (add, create) and color palette. */
import { cn, Popover, PopoverContent, PopoverTrigger } from "@trameo/ui";
import {
  addTag,
  cleanTagName,
  createTag,
  MAX_TAG_NAME,
  removeTag,
  TAG_COLORS,
  type TagColor,
  type TagRecord,
  type TagSnapshot,
  toggleTag,
} from "@trameo/workspace";
import { Check, Plus, Tag as TagIcon, X } from "lucide-react";
import { type CSSProperties, type ReactNode, useId, useMemo, useState } from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { navigate, tagPath } from "./navigation.ts";

/** Base shade of each color; background and text are derived from it for both themes. */
export const TAG_HEX: Record<TagColor, string> = {
  gray: "#8b8b86",
  red: "#e03131",
  orange: "#e8590c",
  yellow: "#d9a400",
  green: "#2f9e44",
  blue: "#3b5bdb",
  purple: "#7048e8",
  pink: "#d6336c",
};

export const TAG_COLOR_LABEL: Record<TagColor, string> = {
  get gray() {
    return t("Gray");
  },
  get red() {
    return t("Red");
  },
  get orange() {
    return t("Orange");
  },
  get yellow() {
    return t("Yellow");
  },
  get green() {
    return t("Green");
  },
  get blue() {
    return t("Blue");
  },
  get purple() {
    return t("Purple");
  },
  get pink() {
    return t("Pink");
  },
};

export function tagStyle(color: TagColor): CSSProperties {
  const hex = TAG_HEX[color];
  return {
    backgroundColor: `color-mix(in srgb, ${hex} 16%, transparent)`,
    color: `color-mix(in srgb, ${hex} 72%, var(--tr-text))`,
  };
}

export function TagDot({ color, className }: { color: TagColor; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn("inline-block size-2.5 shrink-0 rounded-full", className)}
      style={{ backgroundColor: TAG_HEX[color] }}
    />
  );
}

/** Chip of a tag. A click opens the list of the pages that carry it. */
export function TagChip({
  tag,
  onRemove,
  link = true,
}: {
  tag: TagRecord;
  onRemove?: (() => void) | undefined;
  link?: boolean;
}) {
  const label = (
    <span className="truncate" title={tag.name}>
      {tag.name}
    </span>
  );
  return (
    <span
      className="inline-flex h-6 max-w-48 items-center gap-1 rounded-md px-2 text-[12px] font-medium"
      style={tagStyle(tag.color)}
    >
      {link ? (
        <button
          type="button"
          className="min-w-0 truncate hover:underline"
          onClick={(event) => {
            event.stopPropagation();
            navigate(tagPath(tag.id));
          }}
        >
          {label}
        </button>
      ) : (
        label
      )}
      {onRemove && (
        <button
          type="button"
          aria-label={t("Remove the tag {{name}}", { name: tag.name })}
          title={t("Remove the tag")}
          onClick={(event) => {
            event.stopPropagation();
            onRemove();
          }}
          className="-mr-1 grid size-4 shrink-0 place-items-center rounded opacity-60 hover:opacity-100"
        >
          <X className="size-3" />
        </button>
      )}
    </span>
  );
}

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

type Option = { kind: "tag"; tag: TagRecord; checked: boolean } | { kind: "create"; name: string };

/** Filterable list of the workspace's tags, to check for a page; creates a tag if needed. */
export function TagPicker({
  doc,
  pageId,
  pageTags,
  tags,
}: {
  doc: Y.Doc;
  pageId: string;
  /** Raw ids carried by the page. */
  pageTags: readonly string[];
  tags: TagSnapshot;
}) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const listId = useId();
  const checked = useMemo(() => new Set(tags.resolve(pageTags).map((t) => t.id)), [tags, pageTags]);

  const options = useMemo<Option[]>(() => {
    const wanted = fold(query.trim());
    const found: Option[] = tags.tags
      .filter((tag) => fold(tag.name).includes(wanted))
      .map((tag) => ({ kind: "tag", tag, checked: checked.has(tag.id) }));
    const name = cleanTagName(query);
    if (name && !tags.byName(name)) found.push({ kind: "create", name });
    return found;
  }, [query, tags, checked]);
  const current = Math.min(active, Math.max(options.length - 1, 0));

  const choose = (option: Option | undefined) => {
    if (!option) return;
    if (option.kind === "create") {
      addTag(doc, pageId, createTag(doc, option.name));
      setQuery("");
      setActive(0);
      return;
    }
    toggleTag(doc, pageId, option.tag.id, pageTags);
  };

  return (
    <div className="flex flex-col gap-1">
      <input
        role="combobox"
        aria-expanded
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={options.length ? `${listId}-${current}` : undefined}
        aria-label={t("Search or create a tag")}
        placeholder={t("Search or create a tag…")}
        maxLength={MAX_TAG_NAME}
        value={query}
        onChange={(event) => {
          setQuery(event.target.value);
          setActive(0);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") setActive((current + 1) % Math.max(options.length, 1));
          else if (event.key === "ArrowUp") {
            setActive((current - 1 + options.length) % Math.max(options.length, 1));
          } else if (event.key === "Enter") choose(options[current]);
          else return;
          event.preventDefault();
        }}
        className="h-8 rounded-md border border-border bg-bg px-2 text-[13px] outline-none focus:border-accent"
      />
      <div
        id={listId}
        role="listbox"
        aria-multiselectable
        aria-label={t("Tags")}
        className="flex max-h-64 flex-col overflow-y-auto"
      >
        {options.length === 0 && (
          <p className="px-2 py-1.5 text-fg-faint">{t("No tags. Type a name to create one.")}</p>
        )}
        {options.map((option, index) => (
          // biome-ignore lint/a11y/useKeyWithClickEvents: the keyboard is handled by the field (combobox)
          <div
            key={option.kind === "tag" ? option.tag.id : "create"}
            id={`${listId}-${index}`}
            role="option"
            tabIndex={-1}
            aria-selected={option.kind === "tag" ? option.checked : false}
            onMouseDown={(event) => event.preventDefault()}
            onMouseMove={() => setActive(index)}
            onClick={() => choose(option)}
            className={cn(
              "flex h-7 cursor-default items-center gap-2 rounded-md px-2",
              index === current && "bg-bg-hover",
            )}
          >
            {option.kind === "tag" ? (
              <>
                <TagDot color={option.tag.color} />
                <span className="min-w-0 flex-1 truncate">{option.tag.name}</span>
                {option.checked && <Check className="size-3.5 shrink-0 text-accent" />}
              </>
            ) : (
              <>
                <Plus className="size-3.5 shrink-0 text-fg-muted" />
                <span className="min-w-0 flex-1 truncate">
                  {t("Create “{{name}}”", { name: option.name })}
                </span>
              </>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

/** Tags of a page, under its title. */
export function TagBar({
  doc,
  pageId,
  pageTags,
  tags,
  editable,
}: {
  doc: Y.Doc;
  pageId: string;
  pageTags: readonly string[];
  tags: TagSnapshot;
  editable: boolean;
}) {
  const resolved = tags.resolve(pageTags);
  if (!editable && resolved.length === 0) return null;
  return (
    <ul
      aria-label={t("Page tags")}
      className="mb-5 flex flex-wrap items-center gap-1.5 print:hidden"
    >
      {resolved.map((tag) => (
        <li key={tag.id}>
          <TagChip
            tag={tag}
            onRemove={editable ? () => removeTag(doc, pageId, tag.id) : undefined}
          />
        </li>
      ))}
      {editable && (
        <li>
          <Popover>
            <PopoverTrigger asChild>
              <button
                type="button"
                className="inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[12px] text-fg-faint hover:bg-bg-hover hover:text-fg"
              >
                {resolved.length ? <Plus className="size-3.5" /> : <TagIcon className="size-3.5" />}
                {resolved.length ? t("Tag") : t("Add a tag")}
              </button>
            </PopoverTrigger>
            <PopoverContent>
              <TagPicker doc={doc} pageId={pageId} pageTags={pageTags} tags={tags} />
            </PopoverContent>
          </Popover>
        </li>
      )}
    </ul>
  );
}

export function ColorPicker({
  value,
  onChange,
  label = t("Color"),
}: {
  value: TagColor;
  onChange: (color: TagColor) => void;
  label?: string;
}): ReactNode {
  return (
    <div role="radiogroup" aria-label={label} className="flex items-center gap-1">
      {TAG_COLORS.map((color) => (
        // biome-ignore lint/a11y/useSemanticElements: color swatches, not native radio buttons
        <button
          key={color}
          type="button"
          role="radio"
          aria-checked={color === value}
          aria-label={TAG_COLOR_LABEL[color]}
          title={TAG_COLOR_LABEL[color]}
          onClick={() => onChange(color)}
          className={cn(
            "grid size-6 place-items-center rounded-full ring-offset-2 ring-offset-bg",
            color === value && "ring-2 ring-fg-muted",
          )}
        >
          <TagDot color={color} className="size-4" />
        </button>
      ))}
    </div>
  );
}
