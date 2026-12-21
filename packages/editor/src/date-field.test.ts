/** The date field (#476) follows Trameo's language and Date format, not the browser's. */
import { DEFAULT_FORMATS, type FormatSettings } from "@trameo/i18n";
import { describe, expect, it } from "vitest";
import {
  addMonths,
  dayLabel,
  fieldPattern,
  fieldText,
  firstDayOfWeek,
  inRange,
  monthGrid,
  monthTitle,
  parseFieldText,
  weekdayNames,
} from "./date-field.ts";

const fr: FormatSettings = { ...DEFAULT_FORMATS, locale: "fr-FR", timeZone: "Europe/Paris" };
const ch: FormatSettings = { ...fr, locale: "fr-CH" };
const us: FormatSettings = { ...DEFAULT_FORMATS, locale: "en-US" };
const gb: FormatSettings = { ...DEFAULT_FORMATS, locale: "en-GB" };
const now = new Date("2026-12-21T10:00:00Z");
const letters = { day: "jj", month: "mm", year: "aaaa" };

describe("fieldText", () => {
  it("writes the day in the Date format and the locale", () => {
    expect(fieldText("2026-12-26", "numeric", fr)).toBe("26/12/2026");
    expect(fieldText("2026-12-26", "numeric", us)).toBe("12/26/2026");
    expect(fieldText("2026-12-26", "numeric", ch)).toBe("26.12.2026");
    expect(fieldText("2026-12-26", "iso", us)).toBe("2026-12-26");
    expect(fieldText("2026-12-26", "medium", fr)).toBe("26 déc. 2026");
    expect(fieldText("2026-12-26", "long", us)).toBe("Dec 26, 2026");
  });

  it("adds the time in the hour cycle of the locale", () => {
    expect(fieldText("2026-12-26T14:30", "numeric", fr)).toBe("26/12/2026 14:30");
    expect(fieldText("2026-12-26T14:30", "medium", us)).toBe("Dec 26, 2026 02:30 PM");
    expect(fieldText("2026-12-26T14:30", "iso", { ...us, hourCycle: "h23" })).toBe(
      "2026-12-26 14:30",
    );
  });

  it("is empty without a value", () => {
    expect(fieldText("", "medium", fr)).toBe("");
  });
});

describe("fieldPattern", () => {
  it("gives the order of the parts in Trameo's language", () => {
    expect(fieldPattern("medium", fr, letters, false)).toBe("jj/mm/aaaa");
    expect(fieldPattern("numeric", ch, letters, false)).toBe("jj.mm.aaaa");
    expect(fieldPattern("iso", fr, letters, false)).toBe("aaaa-mm-jj");
    expect(fieldPattern("numeric", us, { day: "dd", month: "mm", year: "yyyy" }, true)).toBe(
      "mm/dd/yyyy hh:mm AM",
    );
    expect(fieldPattern("numeric", fr, letters, true)).toBe("jj/mm/aaaa hh:mm");
  });
});

describe("parseFieldText", () => {
  it("reads back what the field shows", () => {
    for (const [value, format, formats] of [
      ["2026-12-26", "numeric", fr],
      ["2026-12-26", "numeric", us],
      ["2026-12-26", "numeric", ch],
      ["2026-12-26", "medium", fr],
      ["2026-12-26", "medium", us],
      ["2026-12-26", "medium", gb],
      ["2026-12-26", "iso", us],
    ] as const) {
      expect(parseFieldText(fieldText(value, format, formats), false, now, formats)).toBe(value);
    }
    for (const formats of [fr, us, gb, ch]) {
      const value = "2027-03-05T14:30";
      expect(parseFieldText(fieldText(value, "medium", formats), true, now, formats)).toBe(value);
      expect(parseFieldText(fieldText(value, "numeric", formats), true, now, formats)).toBe(value);
    }
  });

  it("reads the locale's order, whatever the browser's", () => {
    expect(parseFieldText("5/3/2027", false, now, fr)).toBe("2027-03-05");
    expect(parseFieldText("5/3/2027", false, now, us)).toBe("2027-05-03");
  });

  it("takes the next occurrence without a year", () => {
    expect(parseFieldText("5/3", false, now, fr)).toBe("2027-03-05");
    expect(parseFieldText("26 déc", false, now, fr)).toBe("2026-12-26");
  });

  it("reads typed times", () => {
    expect(parseFieldText("26/12/2026 14h30", true, now, fr)).toBe("2026-12-26T14:30");
    expect(parseFieldText("26 déc. 2026 à 9:05", true, now, fr)).toBe("2026-12-26T09:05");
    expect(parseFieldText("12/26/2026 12:15 am", true, now, us)).toBe("2026-12-26T00:15");
    expect(parseFieldText("Dec 26, 2026, at 3 p.m.", true, now, us)).toBe("2026-12-26T15:00");
  });

  it("puts midnight when no time is typed", () => {
    expect(parseFieldText("26/12/2026", true, now, fr)).toBe("2026-12-26T00:00");
    expect(parseFieldText("26.12", true, now, ch)).toBe("2026-12-26T00:00");
  });

  it("refuses what cannot be read", () => {
    expect(parseFieldText("", false, now, fr)).toBeNull();
    expect(parseFieldText("31/02/2026", false, now, fr)).toBeNull();
    expect(parseFieldText("demain peut-être", false, now, fr)).toBeNull();
    expect(parseFieldText("26/12/2026 25:00", true, now, fr)).toBeNull();
  });
});

describe("inRange", () => {
  it("compares days, both limits optional", () => {
    expect(inRange("2026-12-22", "2026-12-22", "2027-01-21")).toBe(true);
    expect(inRange("2026-12-21", "2026-12-22", "2027-01-21")).toBe(false);
    expect(inRange("2027-01-22", "2026-12-22", "2027-01-21")).toBe(false);
    expect(inRange("2027-01-21T23:00", undefined, "2027-01-21")).toBe(true);
    expect(inRange("1999-01-01")).toBe(true);
  });
});

describe("calendar", () => {
  it("starts the week as the locale expects", () => {
    expect(firstDayOfWeek("fr-FR")).toBe(1);
    expect(firstDayOfWeek("en-GB")).toBe(1);
    expect(firstDayOfWeek("en-US")).toBe(7);
  });

  it("lays out six weeks from the week of the 1st", () => {
    // December 2026 starts on a Tuesday.
    const monday = monthGrid(2026, 12, 1);
    expect(monday).toHaveLength(6);
    expect(monday[0]?.[0]).toEqual({ year: 2026, month: 11, day: 30 });
    expect(monday[0]?.[1]).toEqual({ year: 2026, month: 12, day: 1 });
    const sunday = monthGrid(2026, 12, 7);
    expect(sunday[0]?.[0]).toEqual({ year: 2026, month: 11, day: 29 });
  });

  it("names days and months in Trameo's language", () => {
    expect(weekdayNames(fr, 1)[0]).toBe("lun.");
    expect(weekdayNames(us, 7)[0]).toBe("Sun");
    expect(monthTitle(2026, 12, fr)).toBe("décembre 2026");
    expect(dayLabel({ year: 2026, month: 12, day: 26 }, fr)).toBe("samedi 26 décembre 2026");
  });

  it("moves by month within the month's days", () => {
    expect(addMonths({ year: 2027, month: 1, day: 31 }, 1)).toEqual({
      year: 2027,
      month: 2,
      day: 28,
    });
    expect(addMonths({ year: 2027, month: 1, day: 15 }, -1)).toEqual({
      year: 2026,
      month: 12,
      day: 15,
    });
  });
});
