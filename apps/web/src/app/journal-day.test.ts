import { describe, expect, it } from "vitest";
import { dayPeriod, monthWeeks, weekStart } from "./journal-day.ts";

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

describe("monthWeeks", () => {
  it("lays out December 2026 from Monday", () => {
    const weeks = monthWeeks(2026, 11, 1);
    // December 1st, 2026 is a Tuesday.
    expect(weeks[0]).toEqual([
      null,
      "2026-12-01",
      "2026-12-02",
      "2026-12-03",
      "2026-12-04",
      "2026-12-05",
      "2026-12-06",
    ]);
    expect(weeks.at(-1)?.filter(Boolean).at(-1)).toBe("2026-12-31");
    expect(weeks.every((week) => week.length === 7)).toBe(true);
  });

  it("starts on Sunday when asked", () => {
    expect(monthWeeks(2026, 11, 0)[0]?.slice(0, 3)).toEqual([null, null, "2026-12-01"]);
  });
});

describe("weekStart", () => {
  it("knows Monday and Sunday weeks", () => {
    expect(weekStart("fr-FR")).toBe(1);
    expect([0, 1]).toContain(weekStart("en-US"));
  });
});
