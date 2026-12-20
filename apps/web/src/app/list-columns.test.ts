import { i18n } from "@trameo/i18n";
import { TITLE_COLUMN } from "@trameo/workspace";
import { afterAll, describe, expect, it } from "vitest";
import { listColumnName } from "./list-columns.ts";

describe("listColumnName", () => {
  afterAll(async () => {
    await i18n.changeLanguage("en");
  });

  it("names the title column in the interface language (#508)", async () => {
    await i18n.changeLanguage("en");
    expect(listColumnName(TITLE_COLUMN, null)).toBe("Title");
    await i18n.changeLanguage("fr");
    expect(listColumnName(TITLE_COLUMN, null)).toBe("Titre");
  });
});
