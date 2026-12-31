// @vitest-environment happy-dom
/** Two conversations opened one after the other (#921). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

const answers = vi.hoisted(() => new Map<string, () => void>());
vi.mock("./sync.ts", () => ({ useConnectionStatus: () => "online" }));
vi.mock("./session.tsx", () => ({
  useUser: () => ({ id: "me", preferences: {} }),
  errorMessage: () => "",
}));
vi.mock("./api.ts", () => ({
  api: {
    GET: (path: string, init: { params: { path?: { conversation_id: string } } }) => {
      const id = init.params.path?.conversation_id;
      if (id === undefined) {
        return Promise.resolve({
          data: path.endsWith("conversations")
            ? [
                { id: "slow", title: "Slow" },
                { id: "quick", title: "Quick" },
              ]
            : { available: true, keys: [], pages: [] },
        });
      }
      const messages = [{ id: 1, role: "user", content: `question of ${id}`, error: null }];
      return new Promise((resolve) => answers.set(id, () => resolve({ data: { messages } })));
    },
  },
}));
const { AssistantPanel } = await import("./ai.tsx");

async function open(title: string) {
  const trigger = document.querySelector<HTMLElement>('[aria-haspopup="menu"]');
  await act(async () => {
    trigger?.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  });
  const item = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
    (i) => i.textContent === title,
  );
  await act(async () => item?.click());
}

it("shows the messages of the last one, whatever the order of the answers", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const root = createRoot(document.body.appendChild(document.createElement("div")));
  await act(async () =>
    root.render(
      <QueryClientProvider client={new QueryClient()}>
        <AssistantPanel workspaceId="w" pageId="p" onClose={() => {}} />
      </QueryClientProvider>,
    ),
  );
  await act(async () => {});
  await open("Slow");
  await open("Quick");
  expect([...answers.keys()]).toEqual(["slow", "quick"]);
  await act(async () => answers.get("quick")?.());
  await act(async () => answers.get("slow")?.());
  expect(document.body.textContent).toContain("question of quick");
  expect(document.body.textContent).not.toContain("question of slow");
  act(() => root.unmount());
  vi.unstubAllGlobals();
});
