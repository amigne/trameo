/**
 * Dates dans le texte (issue #6) : un nœud qui garde la date dans un format neutre (jour
 * `AAAA-MM-JJ` ou instant `AAAA-MM-JJTHH:MMZ`, et une fin facultative). Chaque lecteur la
 * voit dans le format de ses préférences, et dans son fuseau pour une heure.
 *
 * Saisie : « @aujourd'hui », « @demain », « @3 sept »… (avec les mentions), ou « /date ».
 * Un clic ouvre un petit panneau pour changer la date, ajouter une heure ou une fin.
 * En Markdown et en texte brut, la date est écrite dans le format neutre.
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

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** Valeur d'un `<input type="date">` (jour local). */
function inputDay(value: DateValue): string {
  if (value.kind === "date") return dateValue(value.year, value.month, value.day);
  return todayValue(new Date(value.time));
}

/** Valeur d'un `<input type="datetime-local">` (heure locale). */
function inputDateTime(value: DateValue): string {
  const d =
    value.kind === "date"
      ? new Date(value.year, value.month - 1, value.day, 9, 0)
      : new Date(value.time);
  return `${todayValue(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Valeur saisie → valeur enregistrée ; null si le champ est vide ou invalide. */
function fromInput(text: string, withTime: boolean): string | null {
  if (!withTime) return parseDateValue(text) ? text : null;
  const local = new Date(text);
  return Number.isNaN(local.getTime()) ? null : dateTimeValue(local);
}

/** Change le type d'une valeur : jour ↔ jour et heure (9 h, heure locale, par défaut). */
function convert(value: string | null, withTime: boolean): string | null {
  const parsed = parseDateValue(value);
  if (!parsed) return null;
  return withTime ? fromInput(inputDateTime(parsed), true) : inputDay(parsed);
}

/** Infobulle : la date en toutes lettres, quel que soit le format choisi. */
function fullTitle(start: unknown, end: unknown): string | undefined {
  return formatDateRange(start, end, { format: "long", relative: false }) ?? undefined;
}

// Ouvre le panneau du prochain nœud date affiché par cet éditeur (insertion par « /date »).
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
  const label = formatDateRange(start, end, settings) ?? "Date invalide";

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
        <span className="trameo-date-popover" role="dialog" aria-label="Modifier la date">
          <label className="trameo-date-field" htmlFor={`${id}-start`}>
            <span>{to ? "Début" : "Date"}</span>
            <input
              id={`${id}-start`}
              // biome-ignore lint/a11y/noAutofocus: le panneau s'ouvre pour changer la date.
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
              <span>Fin</span>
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
            Heure
          </label>
          <label className="trameo-date-check">
            <input
              type="checkbox"
              checked={to !== null}
              onChange={(event) =>
                updateAttributes({ end: event.target.checked ? (start ?? todayValue()) : null })
              }
            />
            Date de fin
          </label>
          <span className="trameo-date-actions">
            <button
              type="button"
              className="trameo-date-action"
              onClick={() => {
                updateAttributes({ start: withTime ? dateTimeValue(new Date()) : todayValue() });
              }}
            >
              Aujourd'hui
            </button>
            <button type="button" className="trameo-date-action" onClick={() => deleteNode()}>
              Supprimer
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
      /** Insère une date à la place de `range` (ou du curseur). */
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
  /** Texte du menu : « Aujourd'hui », « 3 sept. 2026 ». */
  readonly title: string;
  /** Date telle qu'affichée au lecteur (sous le titre). */
  readonly hint: string;
  readonly start: string;
}

/** Dates proposées après « @ » : mots-clés (aujourd'hui, demain…) ou date tapée. */
export function dateSuggestions(
  query: string,
  settings: DateSettings,
  now: Date = new Date(),
): DateSuggestion[] {
  const day = (offset: number) =>
    todayValue(new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset));
  const named: Array<[string, string]> = [
    ["Aujourd'hui", day(0)],
    ["Demain", day(1)],
    ["Hier", day(-1)],
    ["Maintenant", dateTimeValue(now)],
  ];
  const q = foldText(query);
  const out: DateSuggestion[] = [];
  const show = (start: string) => {
    const value = parseDateValue(start) as DateValue;
    return formatDateValue(value, { ...settings, relative: false }, now);
  };
  const typed = parseTypedDate(query, now);
  if (typed) out.push({ title: show(typed), hint: "Date", start: typed });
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
      title: "Date",
      description: "Une date, affichée au format de chaque lecteur",
      keywords: ["date", "jour", "calendrier", "échéance", "aujourd'hui", "heure"],
      icon: CalendarDays,
      group: "Autres blocs",
      run: (editor, range) =>
        editor.chain().focus().insertDate(todayValue(), { range, open: true }).run(),
    },
  ],
};
