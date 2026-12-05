import { DEFAULT_FORMATS, type FormatSettings, i18n } from "@trameo/i18n";
import { beforeAll, describe, expect, it } from "vitest";
import {
  dateTimeValue,
  formatDateRange,
  formatDateValue,
  neutralRange,
  parseDateValue,
  parseTypedDate,
} from "./dates.ts";

const fr: FormatSettings = { ...DEFAULT_FORMATS, locale: "fr-FR", timeZone: "Europe/Paris" };
const us: FormatSettings = { ...DEFAULT_FORMATS, locale: "en-US", timeZone: "America/New_York" };
// Thursday 3 September 2026, 10:00 in Paris.
const now = new Date(Date.UTC(2026, 8, 3, 8, 0));
const day = (y: number, m: number, d: number) =>
  ({ kind: "date", year: y, month: m, day: d }) as const;
const medium = { format: "medium", relative: false } as const;

beforeAll(async () => {
  await i18n.changeLanguage("fr");
});

describe("stored values", () => {
  it("reads a day or an instant, refuses the rest", () => {
    expect(parseDateValue("2026-09-03")).toEqual(day(2026, 9, 3));
    expect(parseDateValue("2026-09-03T12:30Z")).toEqual({
      kind: "datetime",
      time: Date.UTC(2026, 8, 3, 12, 30),
    });
    for (const bad of ["2026-02-30", "2026-9-3", "2026-09-03T24:00Z", "tomorrow", 3, null]) {
      expect(parseDateValue(bad)).toBeNull();
    }
  });

  it("writes an instant in UTC, to the minute", () => {
    expect(dateTimeValue(Date.UTC(2026, 8, 3, 12, 30, 45))).toBe("2026-09-03T12:30Z");
  });

  it("gives a neutral text for exports", () => {
    expect(neutralRange("2026-09-03", null)).toBe("2026-09-03");
    expect(neutralRange("2026-09-03T12:30Z", "2026-09-03T14:00Z")).toBe(
      "2026-09-03 12:30 UTC → 2026-09-03 14:00 UTC",
    );
    expect(neutralRange("anything", null)).toBe("Date");
  });
});

describe("display for the reader", () => {
  it("follows the chosen format, in the reader's language", () => {
    const d = day(2026, 9, 3);
    expect(formatDateValue(d, medium, now, fr)).toBe("3 sept. 2026");
    expect(formatDateValue(d, { format: "numeric", relative: false }, now, fr)).toBe("03/09/2026");
    expect(formatDateValue(d, { format: "iso", relative: false }, now, fr)).toBe("2026-09-03");
    expect(formatDateValue(d, { format: "long", relative: false }, now, fr)).toBe(
      "jeudi 3 septembre 2026",
    );
    expect(formatDateValue(d, medium, now, us)).toBe("Sep 3, 2026");
    expect(formatDateValue(d, { format: "numeric", relative: false }, now, us)).toBe("09/03/2026");
  });

  it("writes near dates in words when asked", () => {
    const rel = { format: "medium", relative: true } as const;
    expect(formatDateValue(day(2026, 9, 3), rel, now, fr)).toBe("aujourd’hui");
    expect(formatDateValue(day(2026, 9, 4), rel, now, fr)).toBe("demain");
    expect(formatDateValue(day(2026, 9, 2), rel, now, fr)).toBe("hier");
    expect(formatDateValue(day(2026, 9, 7), rel, now, fr)).toBe("dans 4 jours");
    expect(formatDateValue(day(2026, 9, 20), rel, now, fr)).toBe("20 sept. 2026");
    expect(formatDateValue(day(2026, 9, 4), rel, now, us)).toBe("tomorrow");
  });

  it("shows the time in the reader's zone", () => {
    const value = parseDateValue("2026-09-03T12:05Z");
    expect(value).not.toBeNull();
    if (!value) return;
    expect(formatDateValue(value, medium, now, fr)).toBe("3 sept. 2026 à 14:05");
    expect(formatDateValue(value, { format: "iso", relative: false }, now, fr)).toBe(
      "2026-09-03 14:05",
    );
    expect(formatDateValue(value, { format: "iso", relative: false }, now, us)).toBe(
      "2026-09-03 08:05 AM",
    );
    const h23 = { ...us, hourCycle: "h23" } as const;
    expect(formatDateValue(value, { format: "iso", relative: false }, now, h23)).toBe(
      "2026-09-03 08:05",
    );
  });

  it("shows a range", () => {
    expect(
      formatDateRange("2026-12-21", "2027-01-04", { format: "numeric", relative: false }, now, fr),
    ).toBe("21/12/2026 → 04/01/2027");
    expect(formatDateRange("tomorrow", null)).toBeNull();
  });
});

describe("typing", () => {
  it("reads the usual forms", () => {
    expect(parseTypedDate("2026-09-05", now, fr)).toBe("2026-09-05");
    expect(parseTypedDate("5/9/2026", now, fr)).toBe("2026-09-05");
    expect(parseTypedDate("05.09.27", now, fr)).toBe("2027-09-05");
    expect(parseTypedDate("5 sept", now, fr)).toBe("2026-09-05");
    expect(parseTypedDate("1er Décembre 2026", now, fr)).toBe("2026-12-01");
    expect(parseTypedDate("3 août", now, fr)).toBe("2027-08-03");
  });

  it("follows the locale's order and reads English months", () => {
    expect(parseTypedDate("9/5/2026", now, us)).toBe("2026-09-05");
    expect(parseTypedDate("Sep 5", now, us)).toBe("2026-09-05");
    expect(parseTypedDate("December 1st, 2026", now, us)).toBe("2026-12-01");
    expect(parseTypedDate("5 march", now, fr)).toBe("2027-03-05");
  });

  it("without a year, takes the next one", () => {
    expect(parseTypedDate("3/9", now, fr)).toBe("2026-09-03");
    expect(parseTypedDate("2/9", now, fr)).toBe("2027-09-02");
  });

  it("refuses the ambiguous and the impossible", () => {
    expect(parseTypedDate("3 ju", now, fr)).toBeNull();
    expect(parseTypedDate("31/2", now, fr)).toBeNull();
    expect(parseTypedDate("Ada", now, fr)).toBeNull();
  });
});
