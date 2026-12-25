// @vitest-environment happy-dom
/** A button copied from another page asks before it runs. */
import type { NodeViewProps } from "@tiptap/react";
import type { ButtonHost, ButtonState } from "@trameo/editor";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ButtonView } from "./button.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let place: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  place?.remove();
  root = null;
  place = null;
});

function show(confirm: boolean) {
  const state: ButtonState = {
    automationId: "a",
    name: "Delete everything",
    canClick: true,
    reason: null,
    canSeeLog: false,
    confirm,
  };
  const click = vi.fn(async () => ({ state: "done" as const }));
  const host: ButtonHost = {
    automations: () => [],
    subscribe: () => () => undefined,
    state: () => state,
    reload: () => undefined,
    link: async () => true,
    click,
    openLog: () => undefined,
  };
  const props = {
    node: { attrs: { blockId: "b1", automation: "a", label: "Say hello" } },
    editor: { isEditable: false, storage: { trameoButtons: { host } } },
    updateAttributes: () => undefined,
    selected: false,
  } as unknown as NodeViewProps;
  place = document.createElement("div");
  document.body.append(place);
  root = createRoot(place);
  act(() => root?.render(<ButtonView {...props} />));
  return click;
}

async function press(text: string) {
  const button = [...(place?.querySelectorAll("button") ?? [])].find((b) => b.textContent === text);
  expect(button, text).toBeDefined();
  await act(async () => button?.click());
}

describe("a click on a button", () => {
  it("runs at once in its own page", async () => {
    const click = show(false);
    await press("Say hello");
    expect(click).toHaveBeenCalledWith("b1", false);
  });

  it("asks first in another page, with the name of the automation", async () => {
    const click = show(true);
    await press("Say hello");
    expect(click).not.toHaveBeenCalled();
    expect(place?.textContent).toContain("Delete everything");
    await press("Cancel");
    expect(place?.textContent).not.toContain("Delete everything");
    await press("Say hello");
    await press("Run");
    expect(click).toHaveBeenCalledOnce();
    expect(click).toHaveBeenCalledWith("b1", true);
  });
});
