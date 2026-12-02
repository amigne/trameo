import { describe, expect, it } from "vitest";
import { daysOf, moveToDay } from "./calendar.ts";

describe("calendar days", () => {
  it("covers a day or a period", () => {
    expect(daysOf({ start: "2026-12-30" })).toEqual(["2026-12-30"]);
    expect(daysOf({ start: "2026-12-30", end: "2027-01-02" })).toEqual([
      "2026-12-30",
      "2026-12-31",
      "2027-01-01",
      "2027-01-02",
    ]);
    expect(daysOf(undefined)).toEqual([]);
    expect(daysOf("texte")).toEqual([]);
  });

  it("moves a value to another day, keeping its length", () => {
    expect(moveToDay(undefined, "2026-12-05")).toEqual({ start: "2026-12-05" });
    expect(moveToDay({ start: "2026-12-01", end: "2026-12-03" }, "2026-12-10")).toEqual({
      start: "2026-12-10",
      end: "2026-12-12",
    });
  });
});
