/**
 * Tâches enrichies (ADR 0009) : statut (en cours, annulée), échéance et personne assignée.
 * `checked` reste la référence pour « fait », comme avant.
 */
import { TaskItem } from "@tiptap/extension-list";
import {
  NodeViewContent,
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
} from "@tiptap/react";
import {
  type BlockDefinition,
  type BlockNode,
  type DateSettings,
  formatDateValue,
  type MarkdownContext,
  parseDateValue,
  useDateSettings,
  useEditable,
} from "@trameo/editor";
import { CalendarDays, MoreHorizontal, User } from "lucide-react";
import { useEffect, useRef, useState } from "react";

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Statut connu, ou le caractère d'origine d'un statut d'Obsidian que Trameo ignore. */
function statusOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" && value.length <= 16 ? value : null;
}

function dueOf(value: unknown): string | null {
  return typeof value === "string" && DATE.test(value) ? value : null;
}

function nameOf(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value.trim() : null;
}

/** Caractère de la case en Markdown : `x`, `/` (en cours), `-` (annulée)… */
export function taskMarker(attrs: Readonly<Record<string, unknown>> | undefined): string {
  if (attrs?.checked === true) return "x";
  const status = statusOf(attrs?.status);
  if (status === "doing") return "/";
  if (status === "cancelled") return "-";
  if (status !== null && [...status].length === 1 && status !== "x" && status !== "X") {
    return status;
  }
  return " ";
}

type Choice = "todo" | "doing" | "done" | "cancelled";
const CHOICES: ReadonlyArray<[Choice, string]> = [
  ["todo", "À faire"],
  ["doing", "En cours"],
  ["done", "Faite"],
  ["cancelled", "Annulée"],
];

function choiceOf(checked: boolean, status: string | null): Choice | null {
  if (checked) return "done";
  if (status === null) return "todo";
  if (status === "doing" || status === "cancelled") return status;
  return null;
}

const dateFormat = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" });
const yearFormat = new Intl.DateTimeFormat("fr-FR", {
  day: "numeric",
  month: "short",
  year: "numeric",
});

/** Échéance au format du lecteur ; au format par défaut, sans l'année en cours. */
function formatDue(due: string, settings: DateSettings): string {
  const value = parseDateValue(due);
  if (!value) return due;
  if (settings.format !== "medium" || settings.relative) return formatDateValue(value, settings);
  const date = new Date(`${due}T00:00:00`);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return (sameYear ? dateFormat : yearFormat).format(date);
}

function isOverdue(due: string): boolean {
  const today = new Date();
  const iso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  return due < iso;
}

function TaskMenu({
  checked,
  status,
  due,
  assignee,
  update,
  onClose,
}: {
  checked: boolean;
  status: string | null;
  due: string | null;
  assignee: string | null;
  update: (attrs: Record<string, unknown>) => void;
  onClose: () => void;
}) {
  const root = useRef<HTMLDivElement>(null);
  const [name, setName] = useState(assignee ?? "");
  const choice = choiceOf(checked, status);

  useEffect(() => {
    const onDown = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) onClose();
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [onClose]);

  return (
    <div
      ref={root}
      className="trameo-task-menu"
      role="dialog"
      aria-label="Réglages de la tâche"
      onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}
    >
      <div className="trameo-task-statuses">
        {CHOICES.map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={choice === value}
            className="trameo-task-status"
            onClick={() =>
              update({
                checked: value === "done",
                status: value === "doing" || value === "cancelled" ? value : null,
              })
            }
          >
            {label}
          </button>
        ))}
      </div>
      <label className="trameo-task-field">
        <CalendarDays size={14} strokeWidth={2} aria-hidden />
        <span>Échéance</span>
        <input
          type="date"
          value={due ?? ""}
          onChange={(event) => update({ due: dueOf(event.target.value) })}
        />
      </label>
      <label className="trameo-task-field">
        <User size={14} strokeWidth={2} aria-hidden />
        <span>Personne</span>
        <input
          value={name}
          placeholder="Nom"
          onChange={(event) => {
            setName(event.target.value);
            update({ assignee: nameOf(event.target.value) });
          }}
        />
      </label>
    </div>
  );
}

function TaskItemView({ node, updateAttributes, editor }: NodeViewProps) {
  const checked = node.attrs.checked === true;
  const status = statusOf(node.attrs.status);
  const due = dueOf(node.attrs.due);
  const assignee = nameOf(node.attrs.assignee);
  const editable = useEditable(editor);
  const [menu, setMenu] = useState(false);
  const choice = choiceOf(checked, status);
  const text = node.textContent || "tâche vide";
  const dates = useDateSettings(editor);

  return (
    <NodeViewWrapper
      data-checked={checked}
      data-status={status ?? undefined}
      className="trameo-task"
    >
      <label contentEditable={false} className="trameo-task-check">
        <input
          type="checkbox"
          checked={checked}
          disabled={!editable}
          aria-label={`${checked ? "Décocher" : "Cocher"} « ${text} »`}
          ref={(input) => {
            if (input) input.indeterminate = !checked && status === "doing";
          }}
          onMouseDown={(event) => event.preventDefault()}
          onChange={(event) => updateAttributes({ checked: event.target.checked, status: null })}
        />
      </label>
      <NodeViewContent className="trameo-task-body" />
      <span className="trameo-task-meta" contentEditable={false}>
        {choice === null && status !== null && (
          <span className="trameo-task-chip" title="Statut importé">
            [{status}]
          </span>
        )}
        {assignee && (
          <span className="trameo-task-chip" title="Personne assignée">
            @{assignee}
          </span>
        )}
        {due && (
          <span
            className="trameo-task-chip"
            data-overdue={(!checked && status !== "cancelled" && isOverdue(due)) || undefined}
            title={`Échéance : ${due}`}
          >
            <CalendarDays size={12} strokeWidth={2} aria-hidden />
            {formatDue(due, dates)}
          </span>
        )}
        {editable && (
          <span className="trameo-task-more">
            <button
              type="button"
              className="trameo-task-button"
              aria-label="Réglages de la tâche"
              aria-haspopup="dialog"
              aria-expanded={menu}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => setMenu((open) => !open)}
            >
              <MoreHorizontal size={14} strokeWidth={2} />
            </button>
            {menu && (
              <TaskMenu
                checked={checked}
                status={status}
                due={due}
                assignee={assignee}
                update={updateAttributes}
                onClose={() => setMenu(false)}
              />
            )}
          </span>
        )}
      </span>
    </NodeViewWrapper>
  );
}

export const TrameoTaskItem = TaskItem.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      status: {
        default: null,
        parseHTML: (element) => statusOf(element.getAttribute("data-status")),
        renderHTML: (attributes) =>
          statusOf(attributes.status) ? { "data-status": attributes.status } : {},
      },
      due: {
        default: null,
        parseHTML: (element) => dueOf(element.getAttribute("data-due")),
        renderHTML: (attributes) => (dueOf(attributes.due) ? { "data-due": attributes.due } : {}),
      },
      assignee: {
        default: null,
        parseHTML: (element) => nameOf(element.getAttribute("data-assignee")),
        renderHTML: (attributes) =>
          nameOf(attributes.assignee) ? { "data-assignee": attributes.assignee } : {},
      },
    };
  },
  addNodeView() {
    return ReactNodeViewRenderer(TaskItemView, {
      as: "li",
      // Mêmes attributs que la vue d'origine de TipTap, sur l'élément de liste lui-même.
      attrs: ({ node }) => ({
        "data-type": "taskItem",
        "data-checked": String(node.attrs.checked === true),
        "data-status": statusOf(node.attrs.status) ?? "",
      }),
    });
  },
}).configure({ nested: true });

/** Personne et échéance, ajoutées à la fin de la première ligne (format d'Obsidian Tasks). */
export function taskSuffix(attrs: Readonly<Record<string, unknown>> | undefined): string {
  const parts: string[] = [];
  const assignee = nameOf(attrs?.assignee);
  const due = dueOf(attrs?.due);
  if (assignee) parts.push(`@${assignee.replace(/\s+/g, " ")}`);
  if (due) parts.push(`📅 ${due}`);
  return parts.join(" ");
}

export function taskItemMarkdown(item: BlockNode, ctx: MarkdownContext): string {
  const body = ctx.blocks(item.content, "\n");
  const suffix = taskSuffix(item.attrs);
  const text =
    suffix === "" ? body : body.replace(/^[^\n]*/, (first) => `${first} ${suffix}`.trimStart());
  return ctx.indent(text, "  ", `- [${taskMarker(item.attrs)}] `);
}

export const taskItem: BlockDefinition = {
  type: "taskItem",
  version: 2,
  extensions: [TrameoTaskItem],
  toMarkdown: (node, ctx) => ctx.blocks(node.content, "\n"),
};
