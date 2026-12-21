// @vitest-environment happy-dom
/**
 * The date field (#476): typed in Trameo's language and Date format, or picked in its
 * calendar. Nothing typed is saved before the field is left or Enter is pressed (#200).
 */
import { DEFAULT_FORMATS, setFormats } from "@trameo/i18n";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DateFieldFormat, DateInput, plausibleDateInput } from "./DateInput.tsx";
import type { DateFormat } from "./dates.ts";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;

beforeEach(() => {
  setFormats({ ...DEFAULT_FORMATS, locale: "fr-FR", timeZone: "Europe/Paris" });
});

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
  setFormats(DEFAULT_FORMATS);
});

interface Options {
  onClear?: () => void;
  min?: string;
  max?: string;
  withTime?: boolean;
  format?: DateFormat;
}

function mount(value: string, onCommit: (value: string) => void, options: Options = {}) {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  const { format = "numeric", withTime = false, ...rest } = options;
  act(() =>
    root?.render(
      <DateFieldFormat.Provider value={format}>
        <DateInput withTime={withTime} value={value} onCommit={onCommit} {...rest} />
      </DateFieldFormat.Provider>,
    ),
  );
  const input = host.querySelector("input");
  if (!input) throw new Error("no input");
  return input;
}

function type(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    input.focus();
    setter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function key(target: Element, name: string, init: KeyboardEventInit = {}) {
  act(() => {
    target.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, ...init }));
  });
}

function openCalendar() {
  const button = host?.querySelector<HTMLButtonElement>(".trameo-date-input-button");
  act(() => button?.click());
  return host?.querySelector<HTMLElement>(".trameo-calendar") ?? null;
}

describe("plausibleDateInput", () => {
  it("keeps only complete values with a four-digit year", () => {
    expect(plausibleDateInput("2026-12-09")).toBe(true);
    expect(plausibleDateInput("2026-12-09T08:30")).toBe(true);
    expect(plausibleDateInput("0202-12-09")).toBe(false);
    expect(plausibleDateInput("")).toBe(false);
  });
});

describe("DateInput", () => {
  it("shows the date in Trameo's language and Date format", () => {
    expect(mount("2026-12-26", vi.fn()).value).toBe("26/12/2026");
    act(() => root?.unmount());
    expect(mount("2026-12-26", vi.fn(), { format: "medium" }).value).toBe("26 déc. 2026");
    act(() => root?.unmount());
    expect(mount("2026-12-26", vi.fn(), { format: "iso" }).value).toBe("2026-12-26");
    act(() => root?.unmount());
    expect(mount("", vi.fn()).placeholder).toBe("jj/mm/aaaa");
  });

  it("saves a typed date once, when the field is left", () => {
    const onCommit = vi.fn();
    const input = mount("2026-01-01", onCommit);
    for (const step of ["1", "15", "15/0", "15/03", "15/03/2", "15/03/2027"]) type(input, step);
    expect(onCommit).not.toHaveBeenCalled();
    act(() => input.blur());
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2027-03-15");
  });

  it("saves on Enter", () => {
    const onCommit = vi.fn();
    const input = mount("", onCommit);
    type(input, "5 mai 2026");
    key(input, "Enter");
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2026-05-05");
  });

  it("saves what was typed when the field goes away without a blur", () => {
    const onCommit = vi.fn();
    const input = mount("2026-01-01", onCommit);
    type(input, "01/01/2028");
    act(() => root?.unmount());
    root = null;
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2028-01-01");
  });

  it("goes back to the saved date when what is typed cannot be read", () => {
    const onCommit = vi.fn();
    const input = mount("2026-01-01", onCommit);
    type(input, "31/02/2026");
    expect(input.getAttribute("aria-invalid")).toBe("true");
    act(() => input.blur());
    expect(onCommit).not.toHaveBeenCalled();
    expect(input.value).toBe("01/01/2026");
  });

  it("refuses a typed date out of min and max", () => {
    const onCommit = vi.fn();
    const input = mount("2026-12-30", onCommit, { min: "2026-12-22", max: "2027-01-21" });
    type(input, "25/01/2027");
    act(() => input.blur());
    expect(onCommit).not.toHaveBeenCalled();
    expect(input.value).toBe("30/12/2026");
  });

  it("clears the date only when the field allows it", () => {
    const onCommit = vi.fn();
    const onClear = vi.fn();
    const input = mount("2026-01-01", onCommit, { onClear });
    type(input, "");
    act(() => input.blur());
    expect(onClear).toHaveBeenCalledOnce();
    act(() => root?.unmount());
    const kept = mount("2026-01-01", onCommit);
    type(kept, "");
    act(() => kept.blur());
    expect(kept.value).toBe("01/01/2026");
    expect(onCommit).not.toHaveBeenCalled();
  });

  it("keeps the time of a date with a time", () => {
    const onCommit = vi.fn();
    const input = mount("2026-12-26T14:30", onCommit, { withTime: true });
    expect(input.value).toBe("26/12/2026 14:30");
    type(input, "27/12/2026 9h05");
    act(() => input.blur());
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2026-12-27T09:05");
  });
});

describe("DateInput calendar", () => {
  it("shows the month in Trameo's language, weeks from Monday", () => {
    mount("2026-12-26", vi.fn());
    const calendar = openCalendar();
    expect(calendar?.querySelector(".trameo-calendar-header span")?.textContent).toBe(
      "décembre 2026",
    );
    expect(calendar?.querySelector("th")?.textContent).toBe("lun.");
    const selected = calendar?.querySelector('[aria-pressed="true"]');
    expect(selected?.getAttribute("aria-label")).toBe("samedi 26 décembre 2026");
    expect(document.activeElement).toBe(selected);
  });

  it("saves a day picked in the calendar at once", () => {
    const onCommit = vi.fn();
    const input = mount("2026-12-26T14:30", onCommit, { withTime: true });
    const calendar = openCalendar();
    const day = calendar?.querySelector<HTMLButtonElement>('[aria-label="lundi 28 décembre 2026"]');
    act(() => day?.click());
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2026-12-28T14:30");
    expect(host?.querySelector(".trameo-calendar")).toBeNull();
    expect(input.value).toBe("28/12/2026 14:30");
  });

  it("moves with the keyboard and picks with Enter", () => {
    const onCommit = vi.fn();
    mount("2026-12-26", onCommit);
    openCalendar();
    key(document.activeElement as Element, "ArrowRight");
    key(document.activeElement as Element, "PageDown");
    expect(document.activeElement?.getAttribute("aria-label")).toBe("mercredi 27 janvier 2027");
    act(() => (document.activeElement as HTMLButtonElement).click());
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2027-01-27");
  });

  it("disables the days out of min and max", () => {
    mount("", vi.fn(), { min: "2026-12-22", max: "2027-01-21" });
    const calendar = openCalendar();
    const before = calendar?.querySelector<HTMLButtonElement>(
      '[aria-label="lundi 21 décembre 2026"]',
    );
    const first = calendar?.querySelector<HTMLButtonElement>(
      '[aria-label="mardi 22 décembre 2026"]',
    );
    expect(before?.disabled).toBe(true);
    expect(first?.disabled).toBe(false);
  });

  it("closes on Escape without letting the key reach the page", () => {
    const outer = vi.fn();
    document.addEventListener("keydown", outer, true);
    mount("2026-12-26", vi.fn());
    openCalendar();
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    document.removeEventListener("keydown", outer, true);
    expect(host?.querySelector(".trameo-calendar")).toBeNull();
    expect(outer).not.toHaveBeenCalled();
  });
});
