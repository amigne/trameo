// @vitest-environment happy-dom
/** `today()` in a table left open (#1053). */
import { createProperty, readProperties, setFormula } from "@trameo/workspace";
import { act, useMemo } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";

const doc = new Y.Doc();
const day = createProperty(doc, "Day", "formula");
setFormula(doc, day, "day(today())");
const properties = readProperties(doc);

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.useFakeTimers();
  vi.setSystemTime(new Date(2026, 11, 30, 23, 50));
  vi.resetModules();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function Cell({ useMoment }: { useMoment: () => string }) {
  const moment = useMoment();
  // biome-ignore lint/correctness/useExhaustiveDependencies: as in the table.
  const values = useMemo(() => properties.values({}), [moment]);
  return <span>{String(values.get(day))}</span>;
}

async function show() {
  const { useMoment } = await import("./moment.ts");
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  act(() => root.render(<Cell useMoment={useMoment} />));
  return { host, close: () => act(() => root.unmount()) };
}

it("computes the formulas again when the day changes", async () => {
  const { host, close } = await show();
  expect(host.textContent).toBe("30");
  act(() => void vi.advanceTimersByTime(9 * 60_000));
  expect(host.textContent).toBe("30");
  act(() => void vi.advanceTimersByTime(60_000));
  expect(host.textContent).toBe("31");
  close();
  expect(vi.getTimerCount()).toBe(0);
});

it("computes them again when the window is shown again", async () => {
  const { host, close } = await show();
  // The computer slept: its timers did not run.
  vi.setSystemTime(new Date(2026, 11, 31, 8, 0));
  act(() => void document.dispatchEvent(new Event("visibilitychange")));
  expect(host.textContent).toBe("31");
  close();
});
