import { afterEach, describe, expect, it, vi } from "vitest";
import { requestTitleFocus, titleFocused, wantsTitleFocus } from "./ui-state.ts";

afterEach(() => {
  vi.useRealTimers();
});

describe("title focus of a page just created (#563)", () => {
  it("is kept for a view mounted again, until the title has the focus", () => {
    requestTitleFocus("new");
    expect(wantsTitleFocus("other")).toBe(false);
    expect(wantsTitleFocus("new")).toBe(true);
    expect(wantsTitleFocus("new")).toBe(true);
    titleFocused("other");
    expect(wantsTitleFocus("new")).toBe(true);
    titleFocused("new");
    expect(wantsTitleFocus("new")).toBe(false);
  });

  it("ends after a few seconds: opening the page later leaves the focus alone", () => {
    vi.useFakeTimers();
    requestTitleFocus("late");
    vi.advanceTimersByTime(6000);
    expect(wantsTitleFocus("late")).toBe(false);
  });
});
