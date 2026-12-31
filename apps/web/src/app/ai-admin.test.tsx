// @vitest-environment happy-dom
/** The AI settings of the instance, sent whole at each change (#1205). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const server = vi.hoisted(() => ({ settings: {} as Record<string, unknown>, puts: 0 }));
vi.mock("./api.ts", () => ({
  api: {
    GET: async (path: string) => ({
      data: path === "/api/v1/admin/ai/settings" ? server.settings : undefined,
    }),
    PUT: async (_path: string, { body }: { body: Record<string, unknown> }) => {
      server.puts += 1;
      await new Promise((resolve) => setTimeout(resolve, 5));
      server.settings = { ...server.settings, ...body };
      return { data: server.settings };
    },
  },
}));
const { AiAdminSection } = await import("./ai-settings.tsx");

let root: Root;
beforeEach(async () => {
  server.puts = 0;
  server.settings = {
    available: true,
    enabled: true,
    order: ["personal", "workspace", "global"],
    owners_custom_urls: true,
    people_custom_urls: true,
    allowed_networks: [],
    default_models: { chat: "openai:a" },
    allowed_models: {},
    embedding_key: null,
    embedding_model: null,
    retention_months: 0,
    currency: "USD",
    prices: null,
    index: null,
    shipped_prices: [],
    shipped_currency: "USD",
    shipped_date: "2026-01-01",
  };
  const host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () =>
    root.render(
      <QueryClientProvider client={queries}>
        <AiAdminSection open />
      </QueryClientProvider>,
    ),
  );
  await act(async () => vi.waitFor(() => expect(document.querySelector("textarea")).toBeTruthy()));
});
afterEach(async () => {
  await act(async () => root.unmount());
  document.body.replaceChildren();
});

function type(field: HTMLInputElement | HTMLTextAreaElement, text: string) {
  act(() => field.focus());
  act(() => {
    const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value")?.set;
    set?.call(field, text);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

it("keeps a field left by a click on another setting", async () => {
  const field = document.querySelector("textarea") as HTMLTextAreaElement;
  type(field, "ollama.lan");
  const box = [...document.querySelectorAll("label")].find((label) =>
    label.textContent?.includes("Workspace owners"),
  );
  await act(async () => {
    field.blur();
    box?.querySelector("input")?.click();
    await vi.waitFor(() => expect(server.puts).toBe(2));
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  expect(server.settings).toMatchObject({
    allowed_networks: ["ollama.lan"],
    owners_custom_urls: false,
  });
  expect(document.querySelector("textarea")?.value).toBe("ollama.lan");
});

it("sends nothing for a preferred model that has not changed", async () => {
  const field = [...document.querySelectorAll("input")].find((i) => i.value === "openai:a");
  await act(async () => {
    field?.focus();
    field?.blur();
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  expect(field).toBeTruthy();
  expect(server.puts).toBe(0);
});
