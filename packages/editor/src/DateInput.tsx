/**
 * A date (or date and time) field that can be typed by hand (#200).
 *
 * A native `<input type="date">` reports a complete value at each key typed in the year
 * (`0002-…`, `0020-…`, `0202-…`): saving each one would sync it and feed it back into the
 * field, which resets the segment being typed. This field keeps what is typed as a draft
 * and saves it when the field is left, on Enter, or when it closes. A value chosen in the
 * browser's calendar, without typing, is saved at once.
 */
import { type InputHTMLAttributes, useEffect, useRef, useState } from "react";

type Props = Omit<InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "type"> & {
  /** `datetime-local` when the value has a time. */
  withTime: boolean;
  /** The saved value, in the input's format (`YYYY-MM-DD` or `YYYY-MM-DDTHH:mm`), or "". */
  value: string;
  /** Called with a complete value of the input's format, never with "". */
  onCommit: (value: string) => void;
};

/** A complete value whose year has four digits: never an intermediate step of typing. */
export function plausibleDateInput(value: string): boolean {
  const match = /^(\d{4,})-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?$/.exec(value);
  return match !== null && Number(match[1]) >= 1000;
}

export function DateInput({ withTime, value, onCommit, onBlur, onKeyDown, ...rest }: Props) {
  const [draft, setDraft] = useState(value);
  const focused = useRef(false);
  const typed = useRef(false);
  const latest = useRef({ draft, value, onCommit });
  latest.current = { draft, value, onCommit };

  // The saved value changed elsewhere (another device, the calendar): show it, unless
  // the field is being typed in.
  useEffect(() => {
    if (!focused.current) setDraft(value);
  }, [value]);

  const commit = (next: string) => {
    typed.current = false;
    const { value: saved, onCommit: save } = latest.current;
    if (next !== saved && plausibleDateInput(next)) save(next);
  };

  // Closing the panel (Escape, click elsewhere) may remove the field without a blur.
  useEffect(
    () => () => {
      const { draft: last, value: saved, onCommit: save } = latest.current;
      if (typed.current && last !== saved && plausibleDateInput(last)) save(last);
    },
    [],
  );

  return (
    <input
      {...rest}
      type={withTime ? "datetime-local" : "date"}
      value={draft}
      onFocus={(event) => {
        focused.current = true;
        rest.onFocus?.(event);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit(event.currentTarget.value);
        else if (event.key.length === 1 || event.key === "Backspace" || event.key === "Delete")
          typed.current = true;
        else if (event.key === "ArrowUp" || event.key === "ArrowDown") typed.current = true;
        onKeyDown?.(event);
      }}
      onChange={(event) => {
        const next = event.target.value;
        setDraft(next);
        // Not typed: chosen in the browser's calendar, saved at once.
        if (!typed.current) commit(next);
      }}
      onBlur={(event) => {
        focused.current = false;
        commit(event.currentTarget.value);
        if (!plausibleDateInput(event.currentTarget.value)) setDraft(latest.current.value);
        onBlur?.(event);
      }}
    />
  );
}
