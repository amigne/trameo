import { describe, expect, it } from "vitest";
import { DEFAULT_FORMATS, dateTimeFormat, formatNumber, parseNumber, zonedDay } from "./formats.ts";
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

  it("shows times in the person's zone and hour cycle", () => {
    const at = Date.UTC(2026, 11, 4, 22, 30);
    const zurich = { ...DEFAULT_FORMATS, locale: "fr-CH" as const, timeZone: "Europe/Zurich" };
    expect(dateTimeFormat(zurich, { timeStyle: "short" }).format(at)).toBe("23:30");
    expect(
      dateTimeFormat({ ...zurich, hourCycle: "h12" }, { timeStyle: "short" }).format(at),
    ).toMatch(/11:30/);
    expect(zonedDay(at, "Asia/Tokyo")).toEqual({ year: 2026, month: 12, day: 5 });
  });

  it("picks the closest offered locale", () => {
    expect(bestLocale(["fr-BE", "en"], "en-US")).toBe("fr-FR");
    expect(bestLocale(["en-GB"], "fr-CH")).toBe("en-GB");
    expect(bestLocale(["de-DE"], "fr-CH")).toBe("fr-CH");
  });
});
