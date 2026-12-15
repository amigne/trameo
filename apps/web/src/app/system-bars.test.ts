import { afterEach, describe, expect, it, vi } from "vitest";
import { followSystemBars, themeBackground } from "./system-bars.ts";

function stubPage(background: () => string, bars?: { setColor(color: string): void }) {
  const observers: Array<() => void> = [];
  const schemes: Array<() => void> = [];
  const root = {} as HTMLElement;
  vi.stubGlobal("window", bars ? { TrameoSystemBars: bars } : {});
  vi.stubGlobal("document", { documentElement: root });
  vi.stubGlobal("getComputedStyle", () => ({ getPropertyValue: background }));
  vi.stubGlobal(
    "MutationObserver",
    class {
      constructor(callback: () => void) {
        observers.push(callback);
      }
      observe() {}
    },
  );
  vi.stubGlobal("matchMedia", () => ({
    addEventListener: (_: string, listener: () => void) => schemes.push(listener),
  }));
  return {
    root,
    themeChanged: () => {
      for (const f of observers) f();
    },
    schemeChanged: () => {
      for (const f of schemes) f();
    },
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("themeBackground", () => {
  it("reads the background of the theme", () => {
    const { root } = stubPage(() => " #191919 ");
    expect(themeBackground(root)).toBe("#191919");
  });

  it("gives nothing for a colour that is not #rrggbb", () => {
    const { root } = stubPage(() => "rgb(25, 25, 25)");
    expect(themeBackground(root)).toBeNull();
  });
});

describe("followSystemBars", () => {
  it("does nothing outside the Android application", () => {
    const background = vi.fn(() => "#ffffff");
    stubPage(background);
    followSystemBars();
    expect(background).not.toHaveBeenCalled();
  });

  it("gives the colour now and each time the theme changes", () => {
    let color = "#ffffff";
    const setColor = vi.fn();
    const page = stubPage(() => color, { setColor });
    followSystemBars();
    expect(setColor).toHaveBeenLastCalledWith("#ffffff");
    color = "#191919";
    page.themeChanged();
    expect(setColor).toHaveBeenLastCalledWith("#191919");
    color = "#ffffff";
    page.schemeChanged();
    expect(setColor).toHaveBeenLastCalledWith("#ffffff");
    page.schemeChanged();
    expect(setColor).toHaveBeenCalledTimes(3);
  });
});
