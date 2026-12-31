// @vitest-environment happy-dom
/** Decimals in the filter of a number column (#914). */
import { createProperty, readProperties, type ViewFilter } from "@trameo/workspace";
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";

vi.mock("./workspace.tsx", () => ({ useWorkspace: () => ({ tree: null }) }));
vi.mock("./people.ts", () => ({ useMembers: () => ({ people: [], name: () => "" }) }));
const { FilterRow } = await import("./DatabaseViewBar.tsx");

const doc = new Y.Doc();
const amount = createProperty(doc, "Amount", "number");
const columns = readProperties(doc);
let saved: ViewFilter[] = [];
let root: Root;

function Filter() {
  const [filter, setFilter] = useState<ViewFilter>({ property: amount, op: "gt" });
  return (
    <FilterRow
      filter={filter}
      columns={columns}
      onChange={(next) => {
        saved.push(next);
        setFilter(next);
      }}
      onRemove={() => {}}
    />
  );
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  saved = [];
  root = createRoot(document.body.appendChild(document.createElement("div")));
  act(() => root.render(<Filter />));
});

afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
});

const field = () => document.querySelector("input") as HTMLInputElement;

/** Types as a person does: each key is added to what the field shows. */
function type(text: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => field().focus());
  for (const key of text) {
    act(() => {
      setter?.call(field(), field().value + key);
      field().dispatchEvent(new Event("input", { bubbles: true }));
    });
  }
}

it.each([
  ["1.5", 1.5],
  ["0.05", 0.05],
  ["-2.25", -2.25],
])("keeps %s as typed", (text, value) => {
  type(text);
  expect(field().value).toBe(text);
  expect(saved.at(-1)?.value).toBe(value);
  act(() => field().blur());
  expect(field().value).toBe(text);
});

it("shows the number of the filter again after a text that is not one", () => {
  type("3x");
  expect(saved.map((f) => f.value)).toEqual([3]);
  act(() => field().blur());
  expect(field().value).toBe("3");
});
