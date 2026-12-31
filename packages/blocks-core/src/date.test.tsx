// @vitest-environment happy-dom
/** Dates in the text, for a reader whose zone is not the one of the browser (#1206). */
import { DEFAULT_DATE_SETTINGS } from "@trameo/editor";
import { DEFAULT_FORMATS, setFormats } from "@trameo/i18n";
import { afterEach, expect, it } from "vitest";
import { dateSuggestions } from "./date.tsx";

afterEach(() => setFormats(DEFAULT_FORMATS));

it.each([
  ["Pacific/Kiritimati", "2026-09-04"],
  ["Pacific/Pago_Pago", "2026-09-03"],
])("offers the days of the reader in %s", (timeZone, today) => {
  setFormats({ ...DEFAULT_FORMATS, timeZone });
  const [first, second] = dateSuggestions("", DEFAULT_DATE_SETTINGS, new Date("2026-09-03T12:00Z"));
  expect(first?.start).toBe(today);
  expect(second?.start).toBe(today.replace(/\d$/, (day) => String(Number(day) + 1)));
});
