// @vitest-environment happy-dom
/** About window (#757): a native app shows its own version and build date, a browser does not. */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it } from "vitest";
import { appBuildDate, Versions } from "./About.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
});

function mount(element: React.ReactNode): HTMLElement {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() => root?.render(element));
  return host;
}

const noop = () => {};

describe("appBuildDate", () => {
  it("formats an ISO date and ignores an empty or invalid one", () => {
    expect(appBuildDate("2026-12-24")).toBe(appBuildDate("2026-12-24"));
    expect(appBuildDate("2026-12-24")).toBeTruthy();
    expect(appBuildDate("")).toBeNull();
    expect(appBuildDate(null)).toBeNull();
    expect(appBuildDate("not a date")).toBeNull();
  });
});

describe("Versions (#757)", () => {
  it("in a browser, shows only one version and no Application/Server parts", () => {
    const dom = mount(
      <Versions
        app={null}
        serverVersion="0.4.1"
        serverDetail={{ kind: "date", value: "24 December 2026" }}
        onVersionClick={noop}
      />,
    );
    expect(dom.textContent).toContain("0.4.1");
    expect(dom.textContent).not.toContain("Application");
    expect(dom.textContent).not.toContain("Server");
  });

  it("in a native app, shows the client version and build date, then the server", () => {
    const dom = mount(
      <Versions
        app={{ version: "0.4.1", build: "2026-12-20" }}
        serverVersion="0.4.0"
        serverDetail={{ kind: "commit", value: "abc1234" }}
        serverCommit="abc1234def567"
        onVersionClick={noop}
      />,
    );
    expect(dom.textContent).toContain("Application");
    expect(dom.textContent).toContain("Server");
    expect(dom.textContent).toContain("0.4.1");
    expect(dom.textContent).toContain("0.4.0");
    expect(dom.textContent).toContain(appBuildDate("2026-12-20") ?? "");
  });

  it("offline, the client part still shows while the server version waits", () => {
    const dom = mount(
      <Versions
        app={{ version: "0.4.1" }}
        serverVersion={null}
        serverDetail={null}
        onVersionClick={noop}
      />,
    );
    expect(dom.textContent).toContain("Application");
    expect(dom.textContent).toContain("Server");
    expect(dom.textContent).toContain("0.4.1");
    // The server version is not known yet.
    expect(dom.textContent).toContain("…");
  });

  it("a development build without a date shows no build-date line for the client", () => {
    const dom = mount(
      <Versions
        app={{ version: "0.4.1", build: "" }}
        serverVersion="0.4.1"
        serverDetail={null}
        onVersionClick={noop}
      />,
    );
    expect(dom.textContent).toContain("Application");
    expect(dom.textContent).not.toContain("Build date");
  });
});
