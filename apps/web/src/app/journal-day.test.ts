import { describe, expect, it } from "vitest";
import { dayPeriod } from "./journal-day.ts";

describe("dayPeriod", () => {
  it("goes from the device's midnight to the next one", () => {
    const { start, end } = dayPeriod("2026-12-08");
    const from = new Date(start);
    expect([from.getFullYear(), from.getMonth(), from.getDate(), from.getHours()]).toEqual([
      2026, 11, 8, 0,
    ]);
    const to = new Date(end);
    expect([to.getDate(), to.getHours()]).toEqual([9, 0]);
  });

  it("crosses the end of a month", () => {
    expect(new Date(dayPeriod("2026-12-31").end).getFullYear()).toBe(2027);
  });
});
