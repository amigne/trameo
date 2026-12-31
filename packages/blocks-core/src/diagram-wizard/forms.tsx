/** The form of each kind of diagram of the wizard (#503). */
import { DateInput } from "@trameo/editor";
import { Button, Field, Input, Select } from "@trameo/ui";
import {
  ArrowDown,
  ArrowUp,
  IndentDecrease,
  IndentIncrease,
  type LucideIcon,
  Plus,
  Trash2,
} from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useRef } from "react";
import { t } from "../i18n.ts";
import {
  DIRECTIONS,
  type Diagram,
  type Direction,
  type Flowchart,
  type FlowLink,
  type FlowStep,
  freeId,
  type Gantt,
  LINKS,
  type LinkStyle,
  levelled,
  type Message,
  type Mindmap,
  type Participant,
  type Period,
  type Pie,
  type Sequence,
  SHAPES,
  type Shape,
  type Slice,
  sliceValue,
  TASK_STATES,
  type Task,
  type TaskState,
  type Timeline,
  tidy,
} from "./model.ts";

const DIRECTION_LABELS: Readonly<Record<Direction, () => string>> = {
  LR: () => t("Left to right"),
  TB: () => t("Top to bottom"),
  RL: () => t("Right to left"),
  BT: () => t("Bottom to top"),
};
const SHAPE_LABELS: Readonly<Record<Shape, () => string>> = {
  box: () => t("Rectangle"),
  round: () => t("Rounded rectangle"),
  pill: () => t("Start or end"),
  decision: () => t("Decision"),
  circle: () => t("Circle"),
  database: () => t("Data store"),
};
const LINK_LABELS: Readonly<Record<LinkStyle, () => string>> = {
  arrow: () => t("Arrow"),
  line: () => t("Line"),
  dotted: () => t("Dotted arrow"),
  thick: () => t("Thick arrow"),
};
const STATE_LABELS: Readonly<Record<TaskState, () => string>> = {
  planned: () => t("Planned"),
  active: () => t("In progress"),
  done: () => t("Done"),
  critical: () => t("Critical"),
  milestone: () => t("Milestone"),
};

/** The items without the one at `index`, or with it moved or replaced. */
const without = <T,>(items: readonly T[], index: number) => items.filter((_, i) => i !== index);
const replaced = <T,>(items: readonly T[], index: number, item: T) =>
  items.map((one, i) => (i === index ? item : one));
function moved<T>(items: readonly T[], index: number, to: number): T[] {
  const list = [...items];
  list.splice(to, 0, ...list.splice(index, 1));
  return list;
}

function Tool({
  icon: Icon,
  label,
  disabled,
  onClick,
}: {
  icon: LucideIcon;
  label: string;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
    >
      <Icon size={14} aria-hidden />
    </Button>
  );
}

/**
 * A list of lines to fill in: each can be moved and removed, a button (or Enter in a text)
 * adds one. The first field of a new line gets the focus.
 */
function Lines<T>({
  title,
  items,
  name,
  add,
  blank,
  onChange,
  onRemove,
  onAdd,
  tools,
  children,
  keep = 0,
}: {
  title: string;
  items: readonly T[];
  /** What a line is called, for screen readers: "Step 2". */
  name: (n: number) => string;
  add: string;
  blank: (after: T | undefined) => T;
  onChange: (items: T[]) => void;
  onRemove?: (index: number) => void;
  onAdd?: (item: T, index: number) => void;
  tools?: (item: T, index: number) => ReactNode;
  children: (item: T, change: (item: T) => void, index: number) => ReactNode;
  /** Number of lines that cannot be removed. */
  keep?: number;
}) {
  const list = useRef<HTMLUListElement>(null);
  const focus = useRef<number | null>(null);
  useEffect(() => {
    if (focus.current === null) return;
    const line = list.current?.children[focus.current];
    focus.current = null;
    line?.querySelector<HTMLElement>("input, select")?.focus();
  });

  const insert = (index: number) => {
    const item = blank(items[index - 1]);
    focus.current = index;
    if (onAdd) onAdd(item, index);
    else onChange([...items.slice(0, index), item, ...items.slice(index)]);
  };
  const enter = (event: KeyboardEvent, index: number) => {
    if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
    // Enter in a date saves what was typed; in a menu, it opens it.
    if (!(event.target instanceof HTMLInputElement) || !event.target.dataset.line) return;
    event.preventDefault();
    insert(index + 1);
  };

  return (
    <fieldset className="trameo-wizard-lines">
      <legend>{title}</legend>
      <ul ref={list}>
        {items.map((item, index) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: every field shows its value.
            key={index}
          >
            <fieldset
              className="trameo-wizard-line"
              aria-label={name(index + 1)}
              onKeyDown={(event) => enter(event, index)}
            >
              <div className="trameo-wizard-fields">
                {children(item, (next) => onChange(replaced(items, index, next)), index)}
              </div>
              <div className="trameo-wizard-tools">
                {tools?.(item, index)}
                <Tool
                  icon={ArrowUp}
                  label={t("Move up")}
                  disabled={index === 0}
                  onClick={() => {
                    focus.current = index - 1;
                    onChange(moved(items, index, index - 1));
                  }}
                />
                <Tool
                  icon={ArrowDown}
                  label={t("Move down")}
                  disabled={index === items.length - 1}
                  onClick={() => {
                    focus.current = index + 1;
                    onChange(moved(items, index, index + 1));
                  }}
                />
                <Tool
                  icon={Trash2}
                  label={t("Remove {{name}}", { name: name(index + 1) })}
                  disabled={items.length <= keep}
                  onClick={() => {
                    focus.current = items.length > 1 ? Math.max(0, index - 1) : null;
                    if (onRemove) onRemove(index);
                    else onChange(without(items, index));
                  }}
                />
              </div>
            </fieldset>
          </li>
        ))}
      </ul>
      <Button size="sm" onClick={() => insert(items.length)}>
        <Plus size={14} aria-hidden />
        {add}
      </Button>
    </fieldset>
  );
}

function Text({
  label,
  value,
  onChange,
  invalid,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  invalid?: string | false;
}) {
  return (
    <span className="trameo-wizard-text">
      <Input
        value={value}
        placeholder={label}
        aria-label={label}
        aria-invalid={invalid ? true : undefined}
        data-line="true"
        onChange={(event) => onChange(event.target.value)}
      />
      {/* Always there: a live region must exist before its text to be announced. */}
      <span aria-live="polite" className="trameo-wizard-invalid">
        {invalid || ""}
      </span>
    </span>
  );
}

function Choice<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <Select
      className="w-auto"
      aria-label={label}
      title={label}
      value={value}
      onChange={(event) => onChange(event.target.value as T)}
    >
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </Select>
  );
}

function choices<T extends string>(
  values: readonly T[],
  labels: Readonly<Record<T, () => string>>,
) {
  return values.map((value) => ({ value, label: labels[value]() }));
}

function Title({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <Field label={t("Title (optional)")}>
      {(props) => (
        <Input {...props} value={value} onChange={(event) => onChange(event.target.value)} />
      )}
    </Field>
  );
}

type FormProps<D> = { diagram: D; onChange: (diagram: D) => void };

const stepName = (n: number) => t("Step {{n}}", { n });
const participantName = (n: number) => t("Participant {{n}}", { n });

function FlowchartForm({ diagram, onChange }: FormProps<Flowchart>) {
  const { steps, links } = diagram;
  const ends = steps.map((step, i) => ({
    value: step.id,
    label: tidy(step.text) || stepName(i + 1),
  }));
  return (
    <>
      <Field label={t("Direction")}>
        {(props) => (
          <Select
            {...props}
            value={diagram.direction}
            onChange={(event) =>
              onChange({ ...diagram, direction: event.target.value as Direction })
            }
          >
            {DIRECTIONS.map((direction) => (
              <option key={direction} value={direction}>
                {DIRECTION_LABELS[direction]()}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Lines<FlowStep>
        title={t("Steps")}
        items={steps}
        name={stepName}
        add={t("Add a step")}
        blank={() => ({ id: freeId("n", steps), text: "", shape: "box" })}
        keep={1}
        onChange={(next) => onChange({ ...diagram, steps: next })}
        // Added at the end, a step follows the last one: the most common case.
        onAdd={(step, index) =>
          onChange({
            ...diagram,
            steps: [...steps.slice(0, index), step, ...steps.slice(index)],
            links:
              index === steps.length && steps.length > 0
                ? [
                    ...links,
                    { from: steps.at(-1)?.id ?? "", to: step.id, text: "", style: "arrow" },
                  ]
                : links,
          })
        }
        onRemove={(index) => {
          const id = steps[index]?.id;
          onChange({
            ...diagram,
            steps: without(steps, index),
            links: links.filter((link) => link.from !== id && link.to !== id),
          });
        }}
      >
        {(step, change) => (
          <>
            <Text
              label={t("Text of the step")}
              value={step.text}
              onChange={(text) => change({ ...step, text })}
            />
            <Choice
              label={t("Shape")}
              value={step.shape}
              options={choices(SHAPES, SHAPE_LABELS)}
              onChange={(shape) => change({ ...step, shape })}
            />
          </>
        )}
      </Lines>
      <Lines<FlowLink>
        title={t("Links")}
        items={links}
        name={(n) => t("Link {{n}}", { n })}
        add={t("Add a link")}
        blank={() => ({
          from: steps[0]?.id ?? "",
          to: steps.at(-1)?.id ?? "",
          text: "",
          style: "arrow",
        })}
        onChange={(next) => onChange({ ...diagram, links: next })}
      >
        {(link, change) => (
          <>
            <Choice
              label={t("From")}
              value={link.from}
              options={ends}
              onChange={(from) => change({ ...link, from })}
            />
            <Choice
              label={t("Kind of link")}
              value={link.style}
              options={choices(LINKS, LINK_LABELS)}
              onChange={(style) => change({ ...link, style })}
            />
            <Choice
              label={t("To")}
              value={link.to}
              options={ends}
              onChange={(to) => change({ ...link, to })}
            />
            <Text
              label={t("Text of the link (optional)")}
              value={link.text}
              onChange={(text) => change({ ...link, text })}
            />
          </>
        )}
      </Lines>
    </>
  );
}

function SequenceForm({ diagram, onChange }: FormProps<Sequence>) {
  const { participants, messages } = diagram;
  const ends = participants.map((one, i) => ({
    value: one.id,
    label: tidy(one.name) || participantName(i + 1),
  }));
  return (
    <>
      <Lines<Participant>
        title={t("Participants")}
        items={participants}
        name={participantName}
        add={t("Add a participant")}
        blank={() => ({ id: freeId("p", participants), name: "", person: false })}
        keep={1}
        onChange={(next) => onChange({ ...diagram, participants: next })}
        onRemove={(index) => {
          const id = participants[index]?.id;
          onChange({
            ...diagram,
            participants: without(participants, index),
            messages: messages.filter((one) => one.from !== id && one.to !== id),
          });
        }}
      >
        {(one, change) => (
          <>
            <Text
              label={t("Name of the participant")}
              value={one.name}
              onChange={(name) => change({ ...one, name })}
            />
            <Choice
              label={t("Drawn as")}
              value={one.person ? "person" : "box"}
              options={[
                { value: "box", label: t("Box") },
                { value: "person", label: t("Person") },
              ]}
              onChange={(value) => change({ ...one, person: value === "person" })}
            />
          </>
        )}
      </Lines>
      <Lines<Message>
        title={t("Messages")}
        items={messages}
        name={(n) => t("Message {{n}}", { n })}
        add={t("Add a message")}
        // An answer to the message above.
        blank={(above) => ({
          from: above?.to ?? participants[0]?.id ?? "",
          to: above?.from ?? participants.at(-1)?.id ?? "",
          text: "",
          reply: above ? !above.reply : false,
        })}
        onChange={(next) => onChange({ ...diagram, messages: next })}
      >
        {(message, change) => (
          <>
            <Choice
              label={t("From")}
              value={message.from}
              options={ends}
              onChange={(from) => change({ ...message, from })}
            />
            <Choice
              label={t("Kind of message")}
              value={message.reply ? "reply" : "call"}
              options={[
                { value: "call", label: t("Message") },
                { value: "reply", label: t("Answer (dotted)") },
              ]}
              onChange={(value) => change({ ...message, reply: value === "reply" })}
            />
            <Choice
              label={t("To")}
              value={message.to}
              options={ends}
              onChange={(to) => change({ ...message, to })}
            />
            <Text
              label={t("Text of the message")}
              value={message.text}
              onChange={(text) => change({ ...message, text })}
            />
          </>
        )}
      </Lines>
      <label className="trameo-wizard-check">
        <input
          type="checkbox"
          checked={diagram.numbered}
          onChange={(event) => onChange({ ...diagram, numbered: event.target.checked })}
        />
        {t("Number the messages")}
      </label>
    </>
  );
}

function GanttForm({ diagram, onChange }: FormProps<Gantt>) {
  return (
    <>
      <Title value={diagram.title} onChange={(title) => onChange({ ...diagram, title })} />
      <Lines<Task>
        title={t("Tasks")}
        items={diagram.tasks}
        name={(n) => t("Task {{n}}", { n })}
        add={t("Add a task")}
        blank={(above) => ({
          name: "",
          section: above?.section ?? "",
          start: above?.end || above?.start || "",
          end: "",
          state: "planned",
        })}
        keep={1}
        onChange={(tasks) => onChange({ ...diagram, tasks })}
      >
        {(task, change) => (
          <>
            <Text
              label={t("Name of the task")}
              value={task.name}
              onChange={(name) => change({ ...task, name })}
              invalid={
                tidy(task.name) !== "" &&
                task.start === "" &&
                t("Choose its first day to show it in the diagram.")
              }
            />
            <DateInput
              withTime={false}
              className="trameo-wizard-date"
              aria-label={t("First day")}
              value={task.start}
              onCommit={(start) =>
                change({ ...task, start, end: task.end !== "" && task.end < start ? "" : task.end })
              }
              onClear={() => change({ ...task, start: "" })}
            />
            {task.state !== "milestone" && (
              <DateInput
                withTime={false}
                className="trameo-wizard-date"
                aria-label={t("Last day")}
                value={task.end}
                min={task.start}
                onCommit={(end) => change({ ...task, end })}
                onClear={() => change({ ...task, end: "" })}
              />
            )}
            <Choice
              label={t("State")}
              value={task.state}
              options={choices(TASK_STATES, STATE_LABELS)}
              onChange={(state) => change({ ...task, state })}
            />
            <Text
              label={t("Section (optional)")}
              value={task.section}
              onChange={(section) => change({ ...task, section })}
            />
          </>
        )}
      </Lines>
    </>
  );
}

function MindmapForm({ diagram, onChange }: FormProps<Mindmap>) {
  const { items } = diagram;
  // An idea takes along those under it.
  const shift = (index: number, by: number) => {
    const from = items[index]?.depth ?? 0;
    let end = index + 1;
    while (end < items.length && (items[end]?.depth ?? 0) > from) end++;
    onChange({
      ...diagram,
      items: levelled(
        items.map((item, i) =>
          i >= index && i < end ? { ...item, depth: item.depth + by } : item,
        ),
      ),
    });
  };
  return (
    <>
      <Field label={t("Central idea")}>
        {(props) => (
          <Input
            {...props}
            value={diagram.root}
            onChange={(event) => onChange({ ...diagram, root: event.target.value })}
          />
        )}
      </Field>
      <Lines
        title={t("Ideas")}
        items={items}
        name={(n) => t("Idea {{n}}", { n })}
        add={t("Add an idea")}
        blank={(above) => ({ text: "", depth: above?.depth ?? 0 })}
        onChange={(next) => onChange({ ...diagram, items: levelled(next) })}
        tools={(item, index) => (
          <>
            <Tool
              icon={IndentDecrease}
              label={t("Move out one level")}
              disabled={item.depth === 0}
              onClick={() => shift(index, -1)}
            />
            <Tool
              icon={IndentIncrease}
              label={t("Move under the idea above")}
              disabled={index === 0 || item.depth > (items[index - 1]?.depth ?? 0)}
              onClick={() => shift(index, 1)}
            />
          </>
        )}
      >
        {(item, change) => (
          <span
            className="trameo-wizard-text"
            style={{ marginInlineStart: `${Math.min(item.depth, 6) * 14}px` }}
          >
            <Input
              value={item.text}
              placeholder={t("Idea")}
              aria-label={t("Idea, level {{level}}", { level: item.depth + 1 })}
              data-line="true"
              onChange={(event) => change({ ...item, text: event.target.value })}
            />
          </span>
        )}
      </Lines>
    </>
  );
}

function TimelineForm({ diagram, onChange }: FormProps<Timeline>) {
  return (
    <>
      <Title value={diagram.title} onChange={(title) => onChange({ ...diagram, title })} />
      <Lines<Period>
        title={t("Periods")}
        items={diagram.periods}
        name={(n) => t("Period {{n}}", { n })}
        add={t("Add a period")}
        blank={() => ({ name: "", events: [""] })}
        keep={1}
        onChange={(periods) => onChange({ ...diagram, periods })}
      >
        {(period, change) => (
          <>
            <Text
              label={t("Period, such as a year")}
              value={period.name}
              onChange={(name) => change({ ...period, name })}
            />
            {period.events.map((event, index) => (
              <span
                // biome-ignore lint/suspicious/noArrayIndexKey: every field shows its value.
                key={index}
                className="trameo-wizard-event"
              >
                <Input
                  value={event}
                  placeholder={t("Event")}
                  aria-label={t("Event {{n}}", { n: index + 1 })}
                  onChange={(e) =>
                    change({ ...period, events: replaced(period.events, index, e.target.value) })
                  }
                />
                <Tool
                  icon={Trash2}
                  label={t("Remove {{name}}", { name: t("Event {{n}}", { n: index + 1 }) })}
                  onClick={() => change({ ...period, events: without(period.events, index) })}
                />
              </span>
            ))}
            <Button
              size="sm"
              variant="ghost"
              onClick={() => change({ ...period, events: [...period.events, ""] })}
            >
              <Plus size={14} aria-hidden />
              {t("Add an event")}
            </Button>
          </>
        )}
      </Lines>
    </>
  );
}

function PieForm({ diagram, onChange }: FormProps<Pie>) {
  return (
    <>
      <Title value={diagram.title} onChange={(title) => onChange({ ...diagram, title })} />
      <Lines<Slice>
        title={t("Shares")}
        items={diagram.slices}
        name={(n) => t("Share {{n}}", { n })}
        add={t("Add a share")}
        blank={() => ({ label: "", value: "" })}
        keep={1}
        onChange={(slices) => onChange({ ...diagram, slices })}
      >
        {(slice, change) => (
          <>
            <Text
              label={t("Name of the share")}
              value={slice.label}
              onChange={(label) => change({ ...slice, label })}
            />
            <Text
              label={t("Value")}
              value={slice.value}
              onChange={(value) => change({ ...slice, value })}
              invalid={
                slice.value.trim() !== "" &&
                sliceValue(slice.value) === null &&
                t("A number above zero.")
              }
            />
          </>
        )}
      </Lines>
      <label className="trameo-wizard-check">
        <input
          type="checkbox"
          checked={diagram.showValues}
          onChange={(event) => onChange({ ...diagram, showValues: event.target.checked })}
        />
        {t("Show the values")}
      </label>
    </>
  );
}

export function DiagramForm({ diagram, onChange }: FormProps<Diagram>) {
  switch (diagram.kind) {
    case "flowchart":
      return <FlowchartForm diagram={diagram} onChange={onChange} />;
    case "sequence":
      return <SequenceForm diagram={diagram} onChange={onChange} />;
    case "gantt":
      return <GanttForm diagram={diagram} onChange={onChange} />;
    case "mindmap":
      return <MindmapForm diagram={diagram} onChange={onChange} />;
    case "timeline":
      return <TimelineForm diagram={diagram} onChange={onChange} />;
    case "pie":
      return <PieForm diagram={diagram} onChange={onChange} />;
  }
}
