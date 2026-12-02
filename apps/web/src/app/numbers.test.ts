import { describe, expect, it } from "vitest";
import { formatNumber } from "./numbers.ts";

// Intl separators are narrow no-break spaces in French: compare without them.
const plain = (text: string) => text.replace(/[\u00a0\u202f]/g, " ");

describe("number formats", () => {
  it("formats in the interface locale", () => {
    expect(formatNumber(3500.5, "plain", "fr-FR")).toBe("3500,5");
    expect(plain(formatNumber(3500.5, "thousands", "fr-FR"))).toBe("3 500,5");
    expect(plain(formatNumber(0.125, "percent", "fr-FR"))).toBe("12,5 %");
    expect(plain(formatNumber(450, "EUR", "fr-FR"))).toBe("450,00 €");
    // The Swiss group separator changed across ICU versions (space or apostrophe).
    expect(plain(formatNumber(3500, "CHF", "fr-CH"))).toMatch(/^3[ ']500[.,]00 CHF$/);
    expect(formatNumber(1234.5, "USD", "en-US")).toBe("$1,234.50");
  });
});
