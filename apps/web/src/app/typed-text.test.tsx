// @vitest-environment happy-dom
/** A text being typed when the page is left without a click (#1154). */
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it } from "vitest";
import { DescriptionInput } from "./DescriptionInput.tsx";
import { navigate, useRoute } from "./navigation.ts";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const saved: string[] = [];
let view: Root | null = null;

function Page() {
  const [value, setValue] = useState("before");
  const save = (text: string) => {
    saved.push(text);
    setValue(text);
  };
  return <DescriptionInput value={value} editable onChange={save} />;
}

function App() {
  return useRoute().kind === "trash" ? <p>trash</p> : <Page />;
}

beforeEach(() => {
  saved.length = 0;
  history.replaceState(null, "", "/");
  const host = document.createElement("div");
  document.body.append(host);
  view = createRoot(host);
  act(() => view?.render(<App />));
});

afterEach(() => {
  act(() => view?.unmount());
  document.body.replaceChildren();
});

function type(text: string): HTMLTextAreaElement {
  const field = document.querySelector("textarea");
  if (!field) throw new Error("no field");
  act(() => field.focus());
  act(() => {
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
    set?.call(field, text);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  return field;
}

it("is saved when a shortcut opens another page", () => {
  type("typed");
  act(() => navigate("/trash"));
  expect(document.body.textContent).toBe("trash");
  expect(saved).toEqual(["typed"]);
});

it("is saved when Back leaves the page", () => {
  type("typed");
  act(() => {
    history.replaceState(null, "", "/trash");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  expect(document.body.textContent).toBe("trash");
  expect(saved).toEqual(["typed"]);
});

it("stays in its field for an anchor of the same page", () => {
  const field = type("typed");
  act(() => navigate("/#heading"));
  expect(document.activeElement).toBe(field);
  expect(saved).toEqual([]);
});

it("is not saved after Escape", () => {
  const field = type("typed");
  act(() => {
    field.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  });
  act(() => navigate("/trash"));
  expect(saved).toEqual([]);
});
