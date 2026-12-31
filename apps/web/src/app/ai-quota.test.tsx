// @vitest-environment happy-dom
/** The quota of an AI key, with a dot between thousands (#1207). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { DEFAULT_FORMATS, setFormats } from "@trameo/i18n";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const sent = vi.hoisted(() => [] as unknown[]);
const KEY = {
  id: "k",
  label: "Key",
  level: "global",
  provider: "openai",
  models: [],
  roles: ["owner"],
  enabled: true,
  quota: { tokens: 100_000, amount: 1234.5, period: "month" },
};
vi.mock("./api.ts", () => ({
  api: {
    GET: async (path: string) => ({ data: path.endsWith("/keys") ? [KEY] : undefined }),
    PATCH: async (_path: string, { body }: { body: unknown }) => {
      sent.push(body);
      return { data: KEY };
    },
  },
}));
const { AiKeys } = await import("./ai-settings.tsx");

let root: Root;
beforeEach(async () => {
  sent.length = 0;
  setFormats({ ...DEFAULT_FORMATS, numberStyle: "1.234,5" });
  root = createRoot(document.body.appendChild(document.createElement("div")));
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () =>
    root.render(
      <QueryClientProvider client={queries}>
        <AiKeys level="global" />
      </QueryClientProvider>,
    ),
  );
  await act(async () => vi.waitFor(() => expect(field("Tokens per person")).toBeTruthy()));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
  setFormats(DEFAULT_FORMATS);
});

const field = (label: string) =>
  document.querySelector<HTMLInputElement>(`[aria-label^="${label}"]`) as HTMLInputElement;

async function change(target: HTMLInputElement | HTMLSelectElement, value: string) {
  await act(async () => target.focus());
  await act(async () => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(target), "value")?.set?.call(
      target,
      value,
    );
    target.dispatchEvent(
      new Event(target instanceof HTMLSelectElement ? "change" : "input", { bubbles: true }),
    );
  });
  await act(async () => target.blur());
}

it("keeps the fields that were not edited", async () => {
  expect(field("Tokens per person").value).toBe("100000");
  expect(field("Amount per person").value).toBe("1234,5");
  await change(field("Period of the quota"), "week");
  await change(field("Amount per person"), "20");
  expect(sent).toEqual([
    { quota: { tokens: 100_000, amount: 1234.5, period: "week" } },
    { quota: { tokens: 100_000, amount: 20, period: "month" } },
  ]);
});

it("reads the separators of a whole number of tokens", async () => {
  await change(field("Tokens per person"), "200.000");
  await change(field("Tokens per person"), "");
  await change(field("Tokens per person"), "many");
  expect(sent).toEqual([
    { quota: { tokens: 200_000, amount: 1234.5, period: "month" } },
    { quota: { tokens: null, amount: 1234.5, period: "month" } },
  ]);
});
