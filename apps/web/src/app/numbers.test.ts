import { DEFAULT_FORMATS, type Locale } from "@trameo/i18n";
import { describe, expect, it } from "vitest";
import { formatNumber } from "./numbers.ts";

// Intl separators are narrow no-break spaces in French: compare without them.
const in_ = (locale: Locale) => ({ ...DEFAULT_FORMATS, locale });
const plain = (text: string) => text.replace(/[\u00a0\u202f]/g, " ");

describe("number formats", () => {
  it("formats in the reader's locale", () => {
    expect(formatNumber(3500.5, "plain", in_("fr-FR"))).toBe("3500,5");
    expect(plain(formatNumber(3500.5, "thousands", in_("fr-FR")))).toBe("3 500,5");
    expect(plain(formatNumber(0.125, "percent", in_("fr-FR")))).toBe("12,5 %");
    expect(plain(formatNumber(450, "EUR", in_("fr-FR")))).toBe("450,00 €");
    // The Swiss group separator changed across ICU versions (space or apostrophe).
    expect(plain(formatNumber(3500, "CHF", in_("fr-CH")))).toMatch(/^3[ ']500[.,]00 CHF$/);
    expect(formatNumber(1234.5, "USD", in_("en-US"))).toBe("$1,234.50");
  });

  it("uses the separators the person chose", () => {
    const swiss = { ...in_("fr-FR"), numberStyle: "1'234.5" } as const;
    expect(formatNumber(3500.5, "thousands", swiss)).toBe("3’500.5");
  });
});
