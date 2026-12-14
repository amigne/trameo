import { describe, expect, it, vi } from "vitest";

let server: string | null = "https://notes.example.org";
vi.mock("./native.ts", () => ({ nativeServer: () => server }));
vi.mock("./i18n.ts", () => ({ useAppT: () => (text: string) => text }));

const address = { pathname: "/p/abc", search: "" };
const replaced: string[] = [];
vi.stubGlobal("window", {});
vi.stubGlobal("location", address);
vi.stubGlobal("history", {
  state: null,
  replaceState: (_state: unknown, _title: string, url: string) => replaced.push(url),
});

const { settingsUrl, takeSettingsLink } = await import("./browser-only.tsx");

describe("settings opened in the browser (#352)", () => {
  it("links to the same window on the server", () => {
    expect(settingsUrl({ dialog: "admin" })).toBe("https://notes.example.org/?settings=admin");
    expect(settingsUrl({ dialog: "account", tab: "tokens" })).toBe(
      "https://notes.example.org/?settings=account&tab=tokens",
    );
  });

  it("has no link outside the application", () => {
    server = null;
    expect(settingsUrl({ dialog: "admin" })).toBeNull();
    server = "https://notes.example.org";
  });

  it("opens the window asked by the address, once", () => {
    address.search = "?settings=account&tab=sessions&x=1";
    expect(takeSettingsLink()).toEqual({ dialog: "account", tab: "sessions" });
    expect(replaced.at(-1)).toBe("/p/abc?x=1");
  });

  it("ignores other addresses", () => {
    replaced.length = 0;
    address.search = "?settings=elsewhere";
    expect(takeSettingsLink()).toBeNull();
    address.search = "";
    expect(takeSettingsLink()).toBeNull();
    expect(replaced).toEqual([]);
  });
});
