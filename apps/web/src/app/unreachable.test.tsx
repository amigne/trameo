// @vitest-environment happy-dom
/** Windows whose request fails on the network: a message, and buttons that work again (#987). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const fails = vi.hoisted(() => async () => {
  throw new TypeError("Failed to fetch");
});
const GET = vi.hoisted(() => vi.fn());
vi.mock("./api.ts", async (original) => ({
  ...(await original<typeof import("./api.ts")>()),
  api: { GET, POST: fails, DELETE: fails, PATCH: fails, PUT: fails },
  useInstance: () => ({ data: null }),
}));
vi.mock("./session.tsx", async (original) => ({
  ...(await original<typeof import("./session.tsx")>()),
  useUser: () => ({ id: "u" }),
}));

const { DeleteAccount } = await import("./DeleteAccount.tsx");
const { ExportDialog } = await import("./ExportDialog.tsx");
const { ImportDialog } = await import("./ImportDialog.tsx");
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  GET.mockResolvedValue({ data: [] });
  root = createRoot(document.body.appendChild(document.createElement("div")));
});

afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const show = (window: ReactNode) =>
  act(async () =>
    root.render(<QueryClientProvider client={new QueryClient()}>{window}</QueryClientProvider>),
  );
const button = (name: string) =>
  [...document.querySelectorAll("button")].find((b) => b.textContent === name);
const press = (name: string) => act(async () => button(name)?.click());
const type = (input: HTMLInputElement, value: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });

it("gives the export back", async () => {
  await show(
    <ExportDialog workspaceId="w" workspaceName="Home" open onOpenChange={() => undefined} />,
  );
  await press("Prepare the export");
  expect(document.body.textContent).toContain("Cannot reach the server.");
  expect(button("Prepare the export")?.disabled).toBe(false);
});

it("does not leave the export window empty when it cannot read the last one", async () => {
  GET.mockRejectedValue(new TypeError("Failed to fetch"));
  await show(
    <ExportDialog workspaceId="w" workspaceName="Home" open onOpenChange={() => undefined} />,
  );
  expect(document.body.textContent).toContain("Cannot reach the server.");
  expect(button("Prepare the export")?.disabled).toBe(false);
});

it("gives the deletion of the account back", async () => {
  GET.mockResolvedValue({ data: { last_admin: false, owned: [], left: [] } });
  await show(<DeleteAccount />);
  await press("Delete my account…");
  await vi.waitFor(() =>
    act(async () => expect(document.querySelector("input[type=password]")).not.toBeNull()),
  );
  await type(document.querySelector("input[type=password]") as HTMLInputElement, "password");
  await act(async () => document.querySelector("form")?.requestSubmit());
  expect(document.body.textContent).toContain("Cannot reach the server.");
  expect(document.querySelector<HTMLButtonElement>("button[type=submit]")?.disabled).toBe(false);
});

it("gives the import from Notion back", async () => {
  await show(<ImportDialog workspaceId="w" open onOpenChange={() => undefined} />);
  await act(async () =>
    document.querySelector<HTMLInputElement>("input[type=radio][value=notion]")?.click(),
  );
  await type(document.querySelector("input[type=password]") as HTMLInputElement, "ntn_1");
  await press("Import");
  expect(document.body.textContent).toContain("Cannot reach the server.");
  expect(button("Import")).toBeDefined();
});
