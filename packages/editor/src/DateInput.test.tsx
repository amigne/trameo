// @vitest-environment happy-dom
/** Typing a date by hand (#200): nothing is saved before the date is complete. */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DateInput, plausibleDateInput } from "./DateInput.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
});

function mount(value: string, onCommit: (value: string) => void): HTMLInputElement {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() => root?.render(<DateInput withTime={false} value={value} onCommit={onCommit} />));
  const input = host.querySelector("input");
  if (!input) throw new Error("no input");
  return input;
}

function change(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    setter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function type(input: HTMLInputElement, key: string, value: string) {
  act(() => {
    input.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
  });
  change(input, value);
}

describe("plausibleDateInput", () => {
  it("keeps only complete values with a four-digit year", () => {
    expect(plausibleDateInput("2026-12-09")).toBe(true);
    expect(plausibleDateInput("2026-12-09T08:30")).toBe(true);
    expect(plausibleDateInput("0202-12-09")).toBe(false);
    expect(plausibleDateInput("0002-12-09")).toBe(false);
    expect(plausibleDateInput("")).toBe(false);
  });
});

describe("DateInput", () => {
  it("saves a typed date once, when the field is left", () => {
    const onCommit = vi.fn();
    const input = mount("2026-01-01", onCommit);
    act(() => input.focus());
    for (const step of ["0002-03-15", "0020-03-15", "0202-03-15", "2027-03-15"]) {
      type(input, step.at(3) ?? "0", step);
    }
    expect(onCommit).not.toHaveBeenCalled();
    expect(input.value).toBe("2027-03-15");
    act(() => input.blur());
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2027-03-15");
  });

  it("saves on Enter", () => {
    const onCommit = vi.fn();
    const input = mount("", onCommit);
    act(() => input.focus());
    type(input, "5", "2026-05-05");
    act(() => {
      input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2026-05-05");
  });

  it("saves a date chosen in the calendar at once", () => {
    const onCommit = vi.fn();
    const input = mount("2026-01-01", onCommit);
    change(input, "2026-02-14");
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2026-02-14");
  });

  it("saves what was typed when the field goes away without a blur", () => {
    const onCommit = vi.fn();
    const input = mount("2026-01-01", onCommit);
    act(() => input.focus());
    type(input, "8", "2028-01-01");
    act(() => root?.unmount());
    root = null;
    expect(onCommit).toHaveBeenCalledExactlyOnceWith("2028-01-01");
  });

  it("goes back to the saved date when left incomplete", () => {
    const onCommit = vi.fn();
    const input = mount("2026-01-01", onCommit);
    act(() => input.focus());
    type(input, "Backspace", "");
    act(() => input.blur());
    expect(onCommit).not.toHaveBeenCalled();
    expect(input.value).toBe("2026-01-01");
  });
});
