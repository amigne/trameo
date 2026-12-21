// @vitest-environment happy-dom
/** Renaming a choice of a select property in its picker (#392). */
import { addOption, createProperty, readProperties } from "@trameo/workspace";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import * as Y from "yjs";
import { OptionNameField } from "./properties.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
});

function setup() {
  const doc = new Y.Doc();
  const status = createProperty(doc, "Status", "select");
  const open = addOption(doc, status, "Open");
  addOption(doc, status, "Closed");
  const option = readProperties(doc)
    .get(status)
    ?.options.find((o) => o.id === open);
  if (!option) throw new Error("no option");
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() => root?.render(<OptionNameField doc={doc} propertyId={status} option={option} />));
  const input = host.querySelector("input") as HTMLInputElement;
  const names = () =>
    readProperties(doc)
      .get(status)
      ?.options.map((o) => o.name);
  return { input, names, host };
}

function type(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  act(() => {
    setter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function press(input: HTMLInputElement, key: string) {
  act(() => {
    input.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true }));
  });
}

describe("OptionNameField", () => {
  it("renames on Enter", () => {
    const { input, names } = setup();
    type(input, "  In progress ");
    press(input, "Enter");
    expect(names()).toEqual(["Closed", "In progress"]);
  });

  it("keeps the name on Escape", () => {
    const { input, names } = setup();
    type(input, "Draft");
    press(input, "Escape");
    expect(input.value).toBe("Open");
    act(() => input.blur());
    expect(names()).toEqual(["Closed", "Open"]);
  });

  it("refuses an empty name and the name of another choice", () => {
    const { input, names, host } = setup();
    type(input, "   ");
    press(input, "Enter");
    expect(host.querySelector('[role="alert"]')?.textContent).toBe("An option needs a name");
    type(input, "closed");
    press(input, "Enter");
    expect(host.querySelector('[role="alert"]')?.textContent).toBe(
      "An option named “closed” already exists",
    );
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(names()).toEqual(["Closed", "Open"]);
  });
});
