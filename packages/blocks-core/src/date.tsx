/**
 * Dates in the text (issue #6): a node that keeps the date in a neutral format (day
 * `YYYY-MM-DD` or instant `YYYY-MM-DDTHH:MMZ`, and an optional end). Each reader sees it
 * in the format of their preferences, and in their time zone for a time.
 *
 * Input: "@today", "@tomorrow", "@sep 3"… (with mentions), or "/date". A click opens a
 * small panel to change the date, add a time or an end. In Markdown and plain text, the
 * date is written in the neutral format.
 */
import { type Editor, mergeAttributes, Node } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import {
  type BlockDefinition,
  type DateSettings,
  type DateValue,
  dateTimeValue,
  dateValue,
  foldText,
  formatDateRange,
  formatDateValue,
  neutralRange,
  parseDateValue,
  parseTypedDate,
  todayValue,
  useDateSettings,
  useEditable,
} from "@trameo/editor";
import { CalendarDays } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { msg, t } from "./i18n.ts";

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** Value of an `<input type="date">` (local day). */
function inputDay(value: DateValue): string {
  if (value.kind === "date") return dateValue(value.year, value.month, value.day);
  return todayValue(new Date(value.time));
}

/** Value of an `<input type="datetime-local">` (local time). */
function inputDateTime(value: DateValue): string {
  const d =
    value.kind === "date"
      ? new Date(value.year, value.month - 1, value.day, 9, 0)
      : new Date(value.time);
  return `${todayValue(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Typed value → stored value; null if the field is empty or invalid. */
function fromInput(text: string, withTime: boolean): string | null {
  if (!withTime) return parseDateValue(text) ? text : null;
  const local = new Date(text);
  return Number.isNaN(local.getTime()) ? null : dateTimeValue(local);
}

/** Changes the type of a value: day ↔ day and time (9 am, local time, by default). */
function convert(value: string | null, withTime: boolean): string | null {
  const parsed = parseDateValue(value);
  if (!parsed) return null;
  return withTime ? fromInput(inputDateTime(parsed), true) : inputDay(parsed);
}

/** Tooltip: the date in full, whatever the chosen format. */
function fullTitle(start: unknown, end: unknown): string | undefined {
  return formatDateRange(start, end, { format: "long", relative: false }) ?? undefined;
}

// Opens the panel of the next date node shown by this editor (insertion through "/date").
const openNext = new WeakSet<Editor>();

function DateView({ node, updateAttributes, editor, deleteNode, selected }: NodeViewProps) {
  const start = textOf(node.attrs.start);
  const end = textOf(node.attrs.end);
  const settings: DateSettings = useDateSettings(editor);
  const editable = useEditable(editor);
  const [open, setOpen] = useState(() => {
    if (!openNext.has(editor)) return false;
    openNext.delete(editor);
    return editable;
  });
  const root = useRef<HTMLSpanElement>(null);
  const id = useId();
  const label = formatDateRange(start, end, settings) ?? t("Invalid date");

  useEffect(() => {
    if (!open) return;
    const onDown = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as globalThis.Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  const from = parseDateValue(start);
  const to = parseDateValue(end);
  const withTime = from?.kind === "datetime";

  const close = () => {
    setOpen(false);
    editor.commands.focus();
  };

  return (
    <NodeViewWrapper
      as="span"
      className="trameo-date"
      ref={root}
      style={{ whiteSpace: "nowrap" }}
      data-selected={selected || undefined}
      data-invalid={from ? undefined : true}
      onKeyDown={(event: React.KeyboardEvent) => {
        if (event.key === "Escape" && open) {
          event.preventDefault();
          close();
        }
      }}
    >
      <button
        type="button"
        className="trameo-date-chip"
        title={fullTitle(start, end)}
        aria-haspopup={editable ? "dialog" : undefined}
        aria-expanded={editable ? open : undefined}
        onClick={() => editable && setOpen((o) => !o)}
      >
        {label}
      </button>
      {open && (
        <span className="trameo-date-popover" role="dialog" aria-label={t("Edit the date")}>
          <label className="trameo-date-field" htmlFor={`${id}-start`}>
            <span>{to ? t("Start") : t("Date")}</span>
            <input
              id={`${id}-start`}
              // biome-ignore lint/a11y/noAutofocus: the panel opens to change the date.
              autoFocus
              type={withTime ? "datetime-local" : "date"}
              value={from ? (withTime ? inputDateTime(from) : inputDay(from)) : ""}
              onChange={(event) => {
                const value = fromInput(event.target.value, withTime);
                if (value) updateAttributes({ start: value });
              }}
            />
          </label>
          {to && (
            <label className="trameo-date-field" htmlFor={`${id}-end`}>
              <span>{t("End")}</span>
              <input
                id={`${id}-end`}
                type={withTime ? "datetime-local" : "date"}
                value={withTime ? inputDateTime(to) : inputDay(to)}
                onChange={(event) => {
                  const value = fromInput(event.target.value, withTime);
                  if (value) updateAttributes({ end: value });
                }}
              />
            </label>
          )}
          <label className="trameo-date-check">
            <input
              type="checkbox"
              checked={withTime}
              onChange={(event) =>
                updateAttributes({
                  start: convert(start, event.target.checked) ?? start,
                  end: convert(end, event.target.checked),
                })
              }
            />
            {t("Time")}
          </label>
          <label className="trameo-date-check">
            <input
              type="checkbox"
              checked={to !== null}
              onChange={(event) =>
                updateAttributes({ end: event.target.checked ? (start ?? todayValue()) : null })
              }
            />
            {t("End date")}
          </label>
          <span className="trameo-date-actions">
            <button
              type="button"
              className="trameo-date-action"
              onClick={() => {
                updateAttributes({ start: withTime ? dateTimeValue(new Date()) : todayValue() });
              }}
            >
              {t("Today")}
            </button>
            <button type="button" className="trameo-date-action" onClick={() => deleteNode()}>
              {t("Delete")}
            </button>
          </span>
        </span>
      )}
    </NodeViewWrapper>
  );
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    trameoDate: {
      /** Inserts a date in place of `range` (or of the caret). */
      insertDate: (
        start: string,
        options?: { range?: { from: number; to: number }; open?: boolean },
      ) => ReturnType;
    };
  }
}

export const DateNode = Node.create({
  name: "date",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    const text = (name: string) => ({
      default: null,
      parseHTML: (element: HTMLElement) => textOf(element.getAttribute(`data-${name}`)),
      renderHTML: (attributes: Record<string, unknown>) =>
        textOf(attributes[name]) ? { [`data-${name}`]: attributes[name] } : {},
    });
    return { start: text("start"), end: text("end") };
  },
  parseHTML: () => [{ tag: 'time[data-type="date"]' }],
  renderHTML: ({ node, HTMLAttributes }) => [
    "time",
    mergeAttributes({ "data-type": "date", class: "trameo-date" }, HTMLAttributes),
    neutralRange(node.attrs.start, node.attrs.end),
  ],
  renderText: ({ node }) => neutralRange(node.attrs.start, node.attrs.end),
  addNodeView: () => ReactNodeViewRenderer(DateView, { as: "span" }),
  addCommands() {
    return {
      insertDate:
        (start, options = {}) =>
        ({ chain, editor }) => {
          if (options.open) openNext.add(editor);
          const content = [
            { type: this.name, attrs: { start } },
            { type: "text", text: " " },
          ];
          return options.range
            ? chain().insertContentAt(options.range, content).run()
            : chain().insertContent(content).run();
        },
    };
  },
});

export interface DateSuggestion {
  /** Menu text: "Today", "Sep 3, 2026". */
  readonly title: string;
  /** Date as shown to the reader (under the title). */
  readonly hint: string;
  readonly start: string;
}

/** Dates offered after "@": keywords (today, tomorrow…) or a typed date. */
export function dateSuggestions(
  query: string,
  settings: DateSettings,
  now: Date = new Date(),
): DateSuggestion[] {
  const day = (offset: number) =>
    todayValue(new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset));
  const named: Array<[string, string]> = [
    [t("Today"), day(0)],
    [t("Tomorrow"), day(1)],
    [t("Yesterday"), day(-1)],
    [t("Now"), dateTimeValue(now)],
  ];
  const q = foldText(query);
  const out: DateSuggestion[] = [];
  const show = (start: string) => {
    const value = parseDateValue(start) as DateValue;
    return formatDateValue(value, { ...settings, relative: false }, now);
  };
  const typed = parseTypedDate(query, now);
  if (typed) out.push({ title: show(typed), hint: t("Date"), start: typed });
  if (q === "" || !typed) {
    for (const [title, start] of named) {
      const words = foldText(title);
      if (q === "" ? title !== "Maintenant" : words.startsWith(q)) {
        out.push({ title, hint: show(start), start });
      }
    }
  }
  return out;
}

export const date: BlockDefinition = {
  type: "date",
  version: 1,
  extensions: [DateNode],
  toMarkdown: (node, ctx) => ctx.escape(neutralRange(node.attrs?.start, node.attrs?.end)),
  plainText: (node) => neutralRange(node.attrs?.start, node.attrs?.end),
  slash: [
    {
      id: "date",
      command: "date",
      title: msg("Date"),
      description: msg("A date, shown in each reader's format"),
      keywords: [
        msg("date"),
        msg("day"),
        msg("calendar"),
        msg("due date"),
        msg("today"),
        msg("time"),
      ],
      icon: CalendarDays,
      group: msg("Other blocks"),
      run: (editor, range) =>
        editor.chain().focus().insertDate(todayValue(), { range, open: true }).run(),
    },
  ],
};
