// @vitest-environment happy-dom
/** The field of a time shows, and writes, the zone in which the time is shown (#1206). */
import { DEFAULT_FORMATS, setFormats } from "@trameo/i18n";
import type { PropertyRecord, PropertyValue } from "@trameo/workspace";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import * as Y from "yjs";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
vi.mock("./session.tsx", () => ({ useUser: () => ({ preferences: {} }) }));
const { ValueEditor } = await import("./properties.tsx");

afterEach(() => setFormats(DEFAULT_FORMATS));

it("keeps the time that was typed", async () => {
  setFormats({ ...DEFAULT_FORMATS, locale: "fr-FR", timeZone: "Asia/Tokyo" });
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  const saved: (PropertyValue | undefined)[] = [];
  const property = { id: "p", name: "Due", type: "date", options: [] };
  await act(async () =>
    root.render(
      <ValueEditor
        doc={new Y.Doc()}
        property={property as unknown as PropertyRecord}
        value={{ start: "2026-09-03T20:00Z" }}
        editable
        onChange={(value: PropertyValue | undefined) => saved.push(value)}
      />,
    ),
  );
  const button = host.querySelector("button");
  expect(button?.textContent).toContain("05:00");
  await act(async () => button?.click());
  const field = document.querySelector<HTMLInputElement>(".trameo-date-input input");
  expect(field?.value).toContain("05:00");
  if (!field) return;
  act(() => field.focus());
  act(() => {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    set?.call(field, field.value.replace("05:00", "00:15"));
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  act(() => field.blur());
  expect(saved).toEqual([{ start: "2026-09-03T15:15Z" }]);
  await act(async () => root.unmount());
});
