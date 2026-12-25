import { describe, expect, it } from "vitest";
import { nextTheme, themeStreak } from "./theme.ts";

describe("nextTheme", () => {
  it("cycles system → light → dark → system", () => {
    expect(nextTheme("system")).toBe("light");
    expect(nextTheme("light")).toBe("dark");
    expect(nextTheme("dark")).toBe("system");
  });
});

describe("themeStreak", () => {
  it("counts the changes that follow one another", () => {
    let streak = { count: 0, at: 0 };
    for (const now of [10_000, 11_000, 13_500]) streak = themeStreak(streak, now);
    expect(streak.count).toBe(3);
    expect(themeStreak(streak, 16_500).count).toBe(1);
  });
});
