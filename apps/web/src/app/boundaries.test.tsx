// @vitest-environment happy-dom
/** Boundaries of the panes and rows (#573): one item that fails leaves the list usable. */
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PaneBoundary, RowBoundary } from "./boundaries.tsx";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
let host: HTMLElement | null = null;

afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = null;
  host = null;
  vi.restoreAllMocks();
});

function mount(element: React.ReactNode): HTMLElement {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() => root?.render(element));
  return host;
}

function Item({ name }: { name: string }) {
  if (name === "broken") throw new Error("cannot draw");
  return <div>{name}</div>;
}

function Cell({ name }: { name: string }) {
  if (name === "broken") throw new Error("cannot draw");
  return (
    <tr>
      <td>{name}</td>
      <td>value</td>
    </tr>
  );
}

describe("RowBoundary", () => {
  it("replaces the item that throws, and draws the others", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const element = mount(
      <>
        {["first", "broken", "last"].map((name) => (
          <RowBoundary key={name} resetKey={name}>
            <Item name={name} />
          </RowBoundary>
        ))}
      </>,
    );
    expect(element.textContent).toBe("firstThis item could not be shown.last");
    expect(element.querySelectorAll('[role="alert"]')).toHaveLength(1);
  });

  it("keeps a table whole: the row that throws becomes one row over every column", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const element = mount(
      <table>
        <tbody>
          {["first", "broken", "last"].map((name) => (
            <RowBoundary key={name} resetKey={name} columns={2}>
              <Cell name={name} />
            </RowBoundary>
          ))}
        </tbody>
      </table>,
    );
    const rows = element.querySelectorAll("tbody > tr");
    expect(rows).toHaveLength(3);
    expect(rows[1]?.querySelector("td")?.getAttribute("colspan")).toBe("2");
    expect(rows[2]?.textContent).toBe("lastvalue");
  });
});

describe("PaneBoundary", () => {
  it("shows what failed with a way to try again, and draws again on another route", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const pane = (name: string) => (
      <>
        <nav>Sidebar</nav>
        <PaneBoundary label="the page" resetKey={name}>
          <Item name={name} />
        </PaneBoundary>
      </>
    );
    const element = mount(pane("broken"));
    expect(element.textContent).toContain("Sidebar");
    expect(element.textContent).toContain("This part of Trameo could not be shown.");
    expect(element.textContent).toContain("cannot draw");
    expect(element.querySelector("button")?.textContent).toBe("Try again");

    act(() => root?.render(pane("another page")));
    expect(element.textContent).toBe("Sidebaranother page");
  });
});
