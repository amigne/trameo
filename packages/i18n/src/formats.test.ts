import { describe, expect, it } from "vitest";
import {
  DEFAULT_FORMATS,
  dateTimeFormat,
  formatNumber,
  parseNumber,
  readNumber,
  zonedDay,
  zonedInstant,
  zonedMinute,
} from "./formats.ts";
import { bestLocale } from "./locales.ts";

const plain = (s: string) => s.replace(/[  ]/g, " ");

describe("formats", () => {
  it("follows the locale, then the person's separators", () => {
    const fr = { ...DEFAULT_FORMATS, locale: "fr-FR" as const };
    expect(plain(formatNumber(1234.5, fr))).toBe("1 234,5");
    expect(formatNumber(1234.5, { ...DEFAULT_FORMATS })).toBe("1,234.5");
    expect(formatNumber(1234.5, { ...fr, numberStyle: "1'234.5" })).toBe("1’234.5");
    expect(formatNumber(1234.5, { ...DEFAULT_FORMATS, numberStyle: "1.234,5" })).toBe("1.234,5");
  });

  it("reads numbers with the person's separators", () => {
    const fr = { ...DEFAULT_FORMATS, locale: "fr-FR" as const };
    expect(parseNumber("1 234,5", fr)).toBe(1234.5);
    expect(parseNumber("1,234.5", DEFAULT_FORMATS)).toBe(1234.5);
    expect(parseNumber("12.5", fr)).toBe(12.5);
    expect(parseNumber("1.234.567", fr)).toBe(1234567);
    expect(parseNumber("abc", fr)).toBeNull();
  });

  const en = DEFAULT_FORMATS;
  const fr = { ...DEFAULT_FORMATS, locale: "fr-FR" as const };
  const dots = { ...DEFAULT_FORMATS, numberStyle: "1.234,5" as const };
  it.each([
    ["1,234", en, 1234],
    ["12,500", en, 12500],
    ["1,234,567.5", en, 1234567.5],
    ["1.234", en, 1.234],
    ["1 234.5", en, 1234.5],
    ["1’234", en, 1234],
    ["-0.5", en, -0.5],
    [".5", en, 0.5],
    ["1e+21", en, 1e21],
    ["3,5", en, null],
    ["1,2345", en, null],
    ["1.234,5", en, null],
    ["1,234", fr, 1.234],
    ["12,500", fr, 12.5],
    ["1\u202f234,5", fr, 1234.5],
    ["12.5", fr, 12.5],
    ["1,234.5", fr, null],
    ["1.234,5", dots, 1234.5],
    ["1.234.567", dots, 1234567],
    ["12.5", dots, 12.5],
    ["1.234", dots, null],
    ["1.234.5", dots, null],
    ["1 2", en, null],
    ["0x10", en, null],
    ["12 €", en, null],
    ["", en, null],
    [".", en, null],
    ["-", en, null],
  ])("reads the number in the text %j only when it is sure (#986)", (text, settings, expected) => {
    expect(readNumber(text, settings)).toBe(expected);
  });

  it("shows times in the person's zone and hour cycle", () => {
    const at = Date.UTC(2026, 11, 4, 22, 30);
    const zurich = { ...DEFAULT_FORMATS, locale: "fr-CH" as const, timeZone: "Europe/Zurich" };
    expect(dateTimeFormat(zurich, { timeStyle: "short" }).format(at)).toBe("23:30");
    expect(
      dateTimeFormat({ ...zurich, hourCycle: "h12" }, { timeStyle: "short" }).format(at),
    ).toMatch(/11:30/);
    expect(zonedDay(at, "Asia/Tokyo")).toEqual({ year: 2026, month: 12, day: 5 });
  });

  it("reads what the clocks of a zone show, and writes it back (#1206)", () => {
    const zone = "Europe/Zurich";
    const at = (text: string) => {
      const time = zonedInstant(text, zone);
      return time === null ? null : new Date(time).toISOString().slice(0, 16);
    };
    expect(at("2026-09-03T14:00")).toBe("2026-09-03T12:00");
    expect(at("2026-12-04T00:30")).toBe("2026-12-03T23:30");
    expect(zonedMinute(Date.UTC(2026, 11, 3, 23, 30), zone)).toBe("2026-12-04T00:30");
    expect(zonedMinute(Date.UTC(2026, 11, 3, 23), zone)).toBe("2026-12-04T00:00");
    // Skipped in spring; shown twice in autumn: the first one.
    expect(at("2026-03-29T02:30")).toBe("2026-03-29T01:30");
    expect(at("2026-10-25T02:30")).toBe("2026-10-25T00:30");
    // Every other hour of the two days comes back as it was.
    for (const start of [Date.UTC(2026, 2, 28), Date.UTC(2026, 9, 24)]) {
      for (const other of [zone, "America/New_York", "Australia/Lord_Howe", "UTC"]) {
        for (let hour = 0; hour < 72; hour++) {
          const text = zonedMinute(start + hour * 3_600_000, other);
          expect(zonedMinute(zonedInstant(text, other) ?? 0, other)).toBe(text);
        }
      }
    }
    expect(at("2026-13-01T10:00")).toBeNull();
    expect(at("")).toBeNull();
  });

  it("picks the closest offered locale", () => {
    expect(bestLocale(["fr-BE", "en"], "en-US")).toBe("fr-FR");
    expect(bestLocale(["en-GB"], "fr-CH")).toBe("en-GB");
    expect(bestLocale(["de-DE"], "fr-CH")).toBe("fr-CH");
  });
});
