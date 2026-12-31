// @vitest-environment happy-dom
/** The scrolling of the tab bar (#1018): its arrows, and the active tab brought into view. */
import { act, useRef } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { dragDirection, hiddenEnds, scrollToShow, useTabStrip } from "./tab-strip.ts";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe("hiddenEnds", () => {
  it("shows an arrow only where tabs are hidden", () => {
    const at = (scrollLeft: number) =>
      hiddenEnds({ scrollLeft, scrollWidth: 500, clientWidth: 300 });
    expect(at(0)).toEqual({ left: false, right: true });
    expect(at(100)).toEqual({ left: true, right: true });
    expect(at(199.6)).toEqual({ left: true, right: false });
    expect(hiddenEnds({ scrollLeft: 0, scrollWidth: 300, clientWidth: 300 })).toEqual({
      left: false,
      right: false,
    });
  });
});

describe("scrollToShow", () => {
  const list = { scrollLeft: 100, clientWidth: 300 };
  it("moves only for a tab that is not whole", () => {
    expect(scrollToShow(list, { start: 150, width: 100 })).toBeNull();
    expect(scrollToShow(list, { start: 40, width: 100 })).toBe(40);
    expect(scrollToShow(list, { start: 350, width: 100 })).toBe(150);
  });
  it("shows the start of a tab wider than the bar", () => {
    expect(scrollToShow(list, { start: 200, width: 400 })).toBe(200);
    expect(scrollToShow(list, { start: 100, width: 400 })).toBeNull();
  });
});

describe("dragDirection", () => {
  it("scrolls near an end and past it", () => {
    expect(dragDirection(110, 100, 500)).toBe(-1);
    expect(dragDirection(20, 100, 500)).toBe(-1);
    expect(dragDirection(300, 100, 500)).toBe(0);
    expect(dragDirection(490, 100, 500)).toBe(1);
  });
});

function Bar({ count, active }: { count: number; active: number }) {
  const list = useRef<HTMLDivElement>(null);
  const strip = useTabStrip(list, String(active), count);
  // As the real bar, before the tabs of the account are read.
  if (count === 0) return null;
  return (
    <>
      {strip.hidden.left && <button type="button" aria-label="left" {...strip.arrow(-1)} />}
      <div ref={list} role="tablist">
        {Array.from({ length: count }, (_, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: a tab is its place here.
          <div key={i} role="tab" tabIndex={-1} aria-selected={i === active} />
        ))}
      </div>
      {strip.hidden.right && <button type="button" aria-label="right" {...strip.arrow(1)} />}
    </>
  );
}

describe("the tab bar", () => {
  /** Tabs of 100 px in a bar of 300 px. */
  const TAB = 100;
  const BAR = 300;
  let root: Root;
  let bar: HTMLElement;
  let resized: () => void = () => undefined;

  const render = async (count: number, active: number) => {
    await act(async () => root.render(<Bar count={count} active={active} />));
    bar = document.querySelector("[role=tablist]") as HTMLElement;
  };
  const arrows = () =>
    [...document.querySelectorAll("button")].map((one) => one.getAttribute("aria-label"));

  beforeEach(() => {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(callback: () => void) {
          resized = callback;
        }
        observe() {}
        disconnect() {}
      },
    );
    const scrolls = new WeakMap<Element, number>();
    const proto = HTMLElement.prototype;
    const isBar = (element: Element) => element.getAttribute("role") === "tablist";
    vi.spyOn(proto, "clientWidth", "get").mockReturnValue(BAR);
    vi.spyOn(proto, "offsetWidth", "get").mockReturnValue(TAB);
    vi.spyOn(proto, "scrollWidth", "get").mockImplementation(function (this: HTMLElement) {
      return Math.max(BAR, this.children.length * TAB);
    });
    vi.spyOn(proto, "scrollLeft", "get").mockImplementation(function (this: HTMLElement) {
      return scrolls.get(this) ?? 0;
    });
    vi.spyOn(proto, "scrollLeft", "set").mockImplementation(function (this: HTMLElement, to) {
      scrolls.set(this, Math.min(Math.max(0, to), this.scrollWidth - BAR));
      this.dispatchEvent(new Event("scroll"));
    });
    proto.scrollBy = function (this: HTMLElement, by?: unknown) {
      this.scrollLeft += (by as { left: number }).left;
    } as typeof proto.scrollBy;
    vi.spyOn(proto, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const parent = this.parentElement;
      const left =
        !isBar(this) && parent ? [...parent.children].indexOf(this) * TAB - parent.scrollLeft : 0;
      return new DOMRect(left, 0, isBar(this) ? BAR : TAB, 32);
    });
    const place = document.createElement("div");
    document.body.replaceChildren(place);
    root = createRoot(place);
  });
  afterEach(async () => {
    await act(async () => root.unmount());
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("has no arrow while the tabs fit, then follows their number", async () => {
    await render(3, 0);
    expect(arrows()).toEqual([]);
    await render(6, 0);
    expect(arrows()).toEqual(["right"]);
    await render(2, 0);
    expect(arrows()).toEqual([]);
  });

  it("brings the active tab into view, and keeps it there when the bar changes", async () => {
    await render(10, 9);
    expect(bar.scrollLeft).toBe(700);
    expect(arrows()).toEqual(["left"]);
    await render(10, 2);
    expect(bar.scrollLeft).toBe(200);
    expect(arrows()).toEqual(["left", "right"]);
    await act(async () => {
      bar.scrollLeft = 600;
      resized();
    });
    expect(bar.scrollLeft).toBe(200);
  });

  it("scrolls by several tabs at each click, and then leaves the bar where it is", async () => {
    await render(10, 0);
    await act(async () => document.querySelector("button")?.click());
    expect(bar.scrollLeft).toBe(225);
    await act(async () => resized());
    expect(bar.scrollLeft).toBe(225);
    expect(arrows()).toEqual(["left", "right"]);
  });

  it("scrolls with a wheel that turns up and down", async () => {
    await render(0, 0);
    await render(10, 0);
    const wheel = new WheelEvent("wheel", { deltaY: 120, cancelable: true });
    await act(async () => bar.dispatchEvent(wheel));
    expect(bar.scrollLeft).toBe(120);
    expect(wheel.defaultPrevented).toBe(true);
  });
});
