/**
 * A date (or date and time) field in Trameo's language and **Date format** (#476): typed
 * by hand, or picked in a calendar. Native `<input type="date">` fields follow the
 * browser's language instead.
 *
 * What is typed stays a draft until the field is left or Enter is pressed (#200): a value
 * saved at each key would sync back into the field while it is typed. A day picked in the
 * calendar is saved at once. A value that cannot be read, or out of `min`/`max`, is not
 * saved and the field shows the saved value again.
 */
import { autoUpdate, computePosition, flip, offset, shift } from "@floating-ui/dom";
import { useFormats } from "@trameo/i18n";
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import {
  createContext,
  type InputHTMLAttributes,
  type KeyboardEvent,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  addDays,
  addMonths,
  type Day,
  dayLabel,
  dayOf,
  dayString,
  fieldPattern,
  fieldText,
  firstDayOfWeek,
  inRange,
  monthGrid,
  monthTitle,
  parseFieldText,
  weekdayNames,
  weekIndex,
} from "./date-field.ts";
import { type DateFormat, todayValue } from "./dates.ts";
import { t } from "./i18n.ts";

/** The account's Date format, for every date field below (`medium` without a provider). */
export const DateFieldFormat = createContext<DateFormat>("medium");

type Props = Omit<
  InputHTMLAttributes<HTMLInputElement>,
  "value" | "onChange" | "type" | "min" | "max" | "className"
> & {
  /** With a time: the value is `YYYY-MM-DDTHH:mm`. */
  withTime: boolean;
  /** The saved value (`YYYY-MM-DD` or `YYYY-MM-DDTHH:mm`), or "". */
  value: string;
  /** Called with a complete value, in `min`/`max`, never with "". */
  onCommit: (value: string) => void;
  /** Called when the field is emptied; without it, emptying the field changes nothing. */
  onClear?: () => void;
  /** First and last days that may be chosen (`YYYY-MM-DD`). */
  min?: string;
  max?: string;
  /** Classes of the field's frame. */
  className?: string;
};

/** A complete value whose year has four digits. */
export function plausibleDateInput(value: string): boolean {
  const match = /^(\d{4,})-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$/.exec(value);
  return match !== null && Number(match[1]) >= 1000;
}

/** Saves a draft if it is readable and changed; true if the field may show the value. */
function saveDraft(
  text: string,
  field: {
    value: string;
    onCommit: (value: string) => void;
    onClear?: (() => void) | undefined;
    read: (text: string) => string | null;
  },
): boolean {
  const next = field.read(text);
  if (next === null) return false;
  if (next === "") {
    if (!field.onClear) return false;
    if (field.value !== "") field.onClear();
    return true;
  }
  if (next !== field.value) field.onCommit(next);
  return true;
}

export function DateInput({
  withTime,
  value,
  onCommit,
  onClear,
  min,
  max,
  className,
  onBlur,
  onKeyDown,
  onFocus,
  ...rest
}: Props) {
  const formats = useFormats();
  const format = useContext(DateFieldFormat);
  const shown = fieldText(value, format, formats);
  const [draft, setDraft] = useState(shown);
  const [open, setOpen] = useState(false);
  const focused = useRef(false);
  const typed = useRef(false);
  const frame = useRef<HTMLSpanElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const calendarId = useId();

  /** What the draft would save: a value, "" to clear, or null when it cannot be read. */
  const read = (text: string): string | null => {
    if (text.trim() === "") return "";
    const parsed = parseFieldText(text, withTime, new Date(), formats);
    return parsed && plausibleDateInput(parsed) && inRange(parsed, min, max) ? parsed : null;
  };

  const latest = useRef({ draft, value, shown, onCommit, onClear, read });
  latest.current = { draft, value, shown, onCommit, onClear, read };

  // The saved value changed elsewhere (another device, the calendar, the language): show
  // it, unless the field is being typed in.
  useEffect(() => {
    if (!focused.current || !typed.current) setDraft(shown);
  }, [shown]);

  const commit = (text: string) => {
    typed.current = false;
    return saveDraft(text, latest.current);
  };

  // Closing the panel around the field (Escape, click elsewhere) may remove it without a blur.
  useEffect(
    () => () => {
      const { draft: last, shown: was } = latest.current;
      if (typed.current && last !== was) saveDraft(last, latest.current);
    },
    [],
  );

  const pick = (day: Day) => {
    const time = withTime ? (value.slice(10) || "T00:00").slice(0, 6) : "";
    const next = `${dayString(day)}${time}`;
    typed.current = false;
    setOpen(false);
    if (next !== value) onCommit(next);
    setDraft(fieldText(next, format, formats));
    input.current?.focus();
  };

  return (
    <span
      ref={frame}
      className={className ? `trameo-date-input ${className}` : "trameo-date-input"}
    >
      <input
        {...rest}
        ref={input}
        type="text"
        autoComplete="off"
        spellCheck={false}
        value={draft}
        placeholder={
          rest.placeholder ??
          fieldPattern(format, formats, { day: t("dd"), month: t("mm"), year: t("yyyy") }, withTime)
        }
        aria-invalid={draft !== shown && latest.current.read(draft) === null ? true : undefined}
        onFocus={(event) => {
          focused.current = true;
          onFocus?.(event);
        }}
        onChange={(event) => {
          typed.current = true;
          setDraft(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            // Enter saves a typed date first; a form around the field is sent at the next one.
            if (typed.current) event.preventDefault();
            if (commit(event.currentTarget.value)) setDraft(latest.current.shown);
          } else if (event.key === "ArrowDown" && event.altKey) {
            event.preventDefault();
            setOpen(true);
          }
          onKeyDown?.(event);
        }}
        onBlur={(event) => {
          focused.current = false;
          if (typed.current && !commit(event.currentTarget.value)) setDraft(latest.current.shown);
          onBlur?.(event);
        }}
      />
      <button
        ref={button}
        type="button"
        className="trameo-date-input-button"
        aria-label={t("Choose in a calendar")}
        title={t("Choose in a calendar")}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? calendarId : undefined}
        disabled={rest.disabled || rest.readOnly}
        // The field keeps the focus: a blur would save a half-typed date first.
        onMouseDown={(event) => event.preventDefault()}
        onClick={() => setOpen((was) => !was)}
      >
        <CalendarDays size={14} strokeWidth={2} aria-hidden />
      </button>
      {open && (
        <Calendar
          id={calendarId}
          anchor={frame}
          selected={dayOf(value)}
          min={min}
          max={max}
          onPick={pick}
          onClose={() => {
            setOpen(false);
            button.current?.focus();
          }}
        />
      )}
    </span>
  );
}

function Calendar({
  id,
  anchor,
  selected,
  min,
  max,
  onPick,
  onClose,
}: {
  id: string;
  anchor: { current: HTMLElement | null };
  selected: Day | null;
  min?: string | undefined;
  max?: string | undefined;
  onPick: (day: Day) => void;
  onClose: () => void;
}) {
  const formats = useFormats();
  const today = dayOf(todayValue(new Date(), formats)) as Day;
  const firstDay = firstDayOfWeek(formats.locale);
  const start = selected ?? clamp(today, min, max);
  const [focus, setFocus] = useState<Day>(start);
  const panel = useRef<HTMLDivElement>(null);
  const grid = useRef<HTMLTableElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useLayoutEffect(() => {
    const reference = anchor.current;
    const floating = panel.current;
    if (!reference || !floating) return;
    return autoUpdate(reference, floating, () => {
      void computePosition(reference, floating, {
        strategy: "fixed",
        placement: "bottom-start",
        middleware: [offset(4), flip(), shift({ padding: 8 })],
      }).then(({ x, y }) => {
        floating.style.left = `${x}px`;
        floating.style.top = `${y}px`;
      });
    });
  }, [anchor]);

  // Escape closes the calendar only, not the dialog or menu around the field: caught on the
  // window, before their listeners on the document.
  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      event.preventDefault();
      closeRef.current();
    };
    const onPointer = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (target && !anchor.current?.contains(target)) closeRef.current();
    };
    window.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPointer, true);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPointer, true);
    };
  }, [anchor]);

  // The focused day takes the focus at the opening and after each move by keyboard, not
  // after a click on the month buttons.
  const moved = useRef(true);
  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    grid.current?.querySelector<HTMLButtonElement>('button[tabindex="0"]')?.focus();
  });

  const weeks = monthGrid(focus.year, focus.month, firstDay);
  const names = weekdayNames(formats, firstDay);
  const allowed = (day: Day) => inRange(dayString(day), min, max);

  const move = (event: KeyboardEvent, day: Day) => {
    const next = nextDay(event, day, firstDay);
    if (!next) return;
    event.preventDefault();
    moved.current = true;
    setFocus(next);
  };

  return (
    <div ref={panel} id={id} className="trameo-calendar" role="dialog" aria-label={t("Calendar")}>
      <div className="trameo-calendar-header">
        <button
          type="button"
          className="trameo-calendar-nav"
          aria-label={t("Previous month")}
          onClick={() => setFocus(addMonths(focus, -1))}
        >
          <ChevronLeft size={14} strokeWidth={2} aria-hidden />
        </button>
        <span aria-live="polite">{monthTitle(focus.year, focus.month, formats)}</span>
        <button
          type="button"
          className="trameo-calendar-nav"
          aria-label={t("Next month")}
          onClick={() => setFocus(addMonths(focus, 1))}
        >
          <ChevronRight size={14} strokeWidth={2} aria-hidden />
        </button>
      </div>
      <table ref={grid} aria-label={monthTitle(focus.year, focus.month, formats)}>
        <thead>
          <tr>
            {names.map((name) => (
              <th key={name} scope="col" abbr={name}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={dayString(week[0] as Day)}>
              {week.map((day) => {
                const key = dayString(day);
                const outside = day.month !== focus.month;
                const isSelected = selected !== null && key === dayString(selected);
                return (
                  <td key={key}>
                    <button
                      type="button"
                      tabIndex={key === dayString(focus) ? 0 : -1}
                      disabled={!allowed(day)}
                      aria-label={dayLabel(day, formats)}
                      aria-current={key === dayString(today) ? "date" : undefined}
                      aria-pressed={isSelected}
                      className={
                        outside
                          ? "trameo-calendar-day trameo-calendar-outside"
                          : "trameo-calendar-day"
                      }
                      onClick={() => onPick(day)}
                      onKeyDown={(event) => move(event, day)}
                    >
                      {day.day}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="trameo-calendar-footer">
        <button
          type="button"
          className="trameo-calendar-nav"
          disabled={!allowed(today)}
          onClick={() => onPick(today)}
        >
          {t("Today")}
        </button>
      </div>
    </div>
  );
}

function clamp(day: Day, min?: string | undefined, max?: string | undefined): Day {
  const text = dayString(day);
  if (min && text < min) return dayOf(min) ?? day;
  if (max && text > max) return dayOf(max) ?? day;
  return day;
}

/** The day a key moves to in the calendar, or null for another key. */
function nextDay(event: KeyboardEvent, day: Day, firstDay: number): Day | null {
  switch (event.key) {
    case "ArrowLeft":
      return addDays(day, -1);
    case "ArrowRight":
      return addDays(day, 1);
    case "ArrowUp":
      return addDays(day, -7);
    case "ArrowDown":
      return addDays(day, 7);
    case "Home":
      return addDays(day, -weekIndex(day, firstDay));
    case "End":
      return addDays(day, 6 - weekIndex(day, firstDay));
    case "PageUp":
      return addMonths(day, event.shiftKey ? -12 : -1);
    case "PageDown":
      return addMonths(day, event.shiftKey ? 12 : 1);
    default:
      return null;
  }
}
