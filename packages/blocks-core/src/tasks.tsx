/**
 * Rich tasks (ADR 0009): status (in progress, cancelled), due date and assigned person.
 * `checked` stays the reference for "done", as before.
 */

import { TaskItem } from "@tiptap/extension-list";
import { NodeViewContent, type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import {
  type BlockDefinition,
  type BlockNode,
  DateInput,
  type DateSettings,
  formatDateValue,
  type MarkdownContext,
  nodeView,
  parseDateValue,
  todayValue,
  useDateSettings,
  useEditable,
} from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { CalendarDays, MoreHorizontal, User } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { msg, t } from "./i18n.ts";

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Known status, or the original character of an Obsidian status that Trameo ignores. */
function statusOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" && value.length <= 16 ? value : null;
}

function dueOf(value: unknown): string | null {
  return typeof value === "string" && DATE.test(value) ? value : null;
}

function nameOf(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value.trim() : null;
}

/** Character of the box in Markdown: `x`, `/` (in progress), `-` (cancelled)… */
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
  ["todo", msg("To do")],
  ["doing", msg("In progress")],
  ["done", msg("Done")],
  ["cancelled", msg("Cancelled")],
];

function choiceOf(checked: boolean, status: string | null): Choice | null {
  if (checked) return "done";
  if (status === null) return "todo";
  if (status === "doing" || status === "cancelled") return status;
  return null;
}

// A due date is a calendar day: drawn in UTC, as written.
const dayFormat = (options: Intl.DateTimeFormatOptions) =>
  dateTimeFormat({ ...currentFormats(), timeZone: "UTC" }, options);

/** Due date in the reader's format; in the default format, without the current year. */
function formatDue(due: string, settings: DateSettings): string {
  const value = parseDateValue(due);
  if (!value) return due;
  if (settings.format !== "medium" || settings.relative) return formatDateValue(value, settings);
  const date = new Date(`${due}T00:00:00Z`);
  const sameYear = due.slice(0, 4) === todayValue().slice(0, 4);
  return dayFormat(
    sameYear
      ? { day: "numeric", month: "short" }
      : { day: "numeric", month: "short", year: "numeric" },
  ).format(date);
}

function isOverdue(due: string): boolean {
  return due < todayValue();
}

/** Whether a due date is in another century than ours. */
export function isFarOff(due: string): boolean {
  return Number.parseInt(due, 10) >= 2100;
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
      aria-label={t("Task settings")}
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
            {t(label)}
          </button>
        ))}
      </div>
      <div className="trameo-task-field">
        <CalendarDays size={14} strokeWidth={2} aria-hidden />
        <span>{t("Due date")}</span>
        <DateInput
          aria-label={t("Due date")}
          withTime={false}
          value={due ?? ""}
          onCommit={(value) => update({ due: dueOf(value) })}
          onClear={() => update({ due: null })}
        />
      </div>
      {due !== null && isFarOff(due) && <p className="trameo-task-remark">Optimiste.</p>}
      <label className="trameo-task-field">
        <User size={14} strokeWidth={2} aria-hidden />
        <span>{t("Person")}</span>
        <input
          value={name}
          placeholder={t("Name")}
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
  const text = node.textContent || t("empty task");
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
          aria-label={checked ? t("Uncheck “{{text}}”", { text }) : t("Check “{{text}}”", { text })}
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
          <span className="trameo-task-chip" title={t("Imported status")}>
            [{status}]
          </span>
        )}
        {assignee && (
          <span className="trameo-task-chip" title={t("Assigned person")}>
            @{assignee}
          </span>
        )}
        {due && (
          <span
            className="trameo-task-chip"
            data-overdue={(!checked && status !== "cancelled" && isOverdue(due)) || undefined}
            title={t("Due date: {{due}}", { due })}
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
              aria-label={t("Task settings")}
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

const TrameoTaskItem = TaskItem.extend({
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
    return nodeView(TaskItemView, {
      as: "li",
      // Same attributes as TipTap's original view, on the list item itself.
      attrs: ({ node }) => ({
        "data-type": "taskItem",
        "data-checked": String(node.attrs.checked === true),
        "data-status": statusOf(node.attrs.status) ?? "",
      }),
    });
  },
}).configure({ nested: true });

/** Person and due date, added at the end of the first line (Obsidian Tasks format). */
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
