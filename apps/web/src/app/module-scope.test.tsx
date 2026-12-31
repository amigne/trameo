// @vitest-environment happy-dom
/** Unticking the last workspace of a module does not open it to all of them (#916). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const { saved } = vi.hoisted(() => ({ saved: [] as string[][] }));

vi.mock("./api.ts", async (original) => ({
  ...(await original<typeof import("./api.ts")>()),
  api: {
    GET: async () => ({
      data: [
        { id: "a", name: "Alpha" },
        { id: "b", name: "Beta" },
      ],
    }),
    PATCH: async (_path: string, options: { body: { workspace_ids: string[] } }) => {
      saved.push(options.body.workspace_ids);
      return {};
    },
  },
}));

const { Scope } = await import("./Modules.tsx");

let root: Root | null = null;

beforeEach(async () => {
  saved.length = 0;
  const host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  const module = { id: "progress", workspace_ids: ["a"] } as Parameters<typeof Scope>[0]["module"];
  await act(async () => {
    root?.render(
      <QueryClientProvider client={new QueryClient()}>
        <Scope module={module} />
      </QueryClientProvider>,
    );
  });
  // The list of the workspaces comes with an answer of the server.
  await vi.waitFor(() => act(async () => expect(label("Beta")).toBeDefined()));
});

afterEach(() => {
  act(() => root?.unmount());
  document.body.replaceChildren();
});

const label = (text: string) =>
  [...document.querySelectorAll("label")].find((l) => l.textContent === text);
const ticked = (text: string) => label(text)?.querySelector("input")?.checked;

async function click(element: HTMLElement | undefined) {
  expect(element).toBeDefined();
  await act(async () => {
    element?.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const button = (text: string) =>
  [...document.querySelectorAll("button")].find((b) => b.textContent === text);

it("saves nothing when the last workspace is unticked, then the next one ticked", async () => {
  await click(label("Alpha"));
  expect(saved).toEqual([]);
  expect(ticked("Alpha")).toBe(false);
  expect(document.querySelector('[role="alert"]')).not.toBeNull();
  await click(label("Beta"));
  expect(saved).toEqual([["b"]]);
});

it("opens the module to every workspace once confirmed", async () => {
  await click(label("Alpha"));
  await click(button("Allow every workspace"));
  expect(saved).toEqual([[]]);
});

it("ticks the workspace again when cancelled", async () => {
  await click(label("Alpha"));
  await click(button("Cancel"));
  expect(saved).toEqual([]);
  expect(ticked("Alpha")).toBe(true);
});
