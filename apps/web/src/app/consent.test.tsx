// @vitest-environment happy-dom
/** The answer to an application that asks for access, when the network fails (#964). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const POST = vi.hoisted(() => vi.fn());
vi.mock("./api.ts", async (original) => ({
  ...(await original<typeof import("./api.ts")>()),
  api: {
    GET: async (path: string) => ({
      data: path.includes("oauth")
        ? { client_name: "Client", redirect_host: "client.example", access: "read" }
        : path.includes("connections")
          ? { name: "Client", code: "ABCD" }
          : [],
    }),
    POST,
  },
}));
vi.mock("./session.tsx", async (original) => ({
  ...(await original<typeof import("./session.tsx")>()),
  useSession: () => ({ state: { kind: "anonymous" }, logout: async () => {} }),
}));

const { OAuthConsent } = await import("./OAuthConsent.tsx");
const { ReadingConsent } = await import("./ReadingConsent.tsx");
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  POST.mockRejectedValue(new TypeError("Failed to fetch"));
  root = createRoot(document.body.appendChild(document.createElement("div")));
});

afterEach(() => {
  act(() => root.unmount());
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const allow = () => [...document.querySelectorAll("button")].find((b) => b.textContent === "Allow");

it.each([
  ["OAuth", OAuthConsent],
  ["add-on", ReadingConsent],
])("says so, and gives the buttons back (%s)", async (_name, Consent) => {
  history.replaceState(null, "", "/connect?code=ABCD");
  await act(async () =>
    root.render(
      <QueryClientProvider client={new QueryClient()}>
        <Consent />
      </QueryClientProvider>,
    ),
  );
  await vi.waitFor(() => act(async () => expect(allow()).toBeDefined()));
  await act(async () => allow()?.click());
  expect(POST).toHaveBeenCalled();
  expect(document.body.textContent).toContain("Cannot reach the server.");
  expect(allow()?.disabled).toBe(false);
});
