// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it } from "vitest";
import { EmptyList } from "./DeletedWorkspaces.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

it("says that a list could not be loaded, not that it is empty (#989)", () => {
  const box = document.createElement("div");
  const root = createRoot(box);
  const shown = (failed: boolean, pending: boolean) => {
    act(() => root.render(<EmptyList failed={failed} pending={pending} />));
    return box.textContent;
  };
  expect(shown(true, false)).toBe("The list could not be loaded.");
  expect(shown(false, true)).toBe("Loading…");
  expect(shown(false, false)).toBe("None.");
  act(() => root.unmount());
});
