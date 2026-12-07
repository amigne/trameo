import { describe, expect, it } from "vitest";
import { buildDetail } from "./build-info.ts";

describe("build detail in the About window", () => {
  it("shows the short commit of a build that is not a release", () => {
    expect(
      buildDetail({ commit: "330c3491a2b4", release: false, date: "2026-12-07T10:00:00Z" }),
    ).toEqual({
      kind: "commit",
      value: "330c349",
    });
  });

  it("shows the build date of a release", () => {
    const detail = buildDetail({
      commit: "330c3491a2b4",
      release: true,
      date: "2026-12-07T10:00:00Z",
    });
    expect(detail?.kind).toBe("date");
    expect(detail?.value).toContain("2026");
  });

  it("falls back to the build date without a commit, and to nothing without either", () => {
    expect(buildDetail({ commit: "", release: false, date: "2026-12-07T10:00:00Z" })?.kind).toBe(
      "date",
    );
    expect(buildDetail({ commit: "", release: false, date: "" })).toBeNull();
  });
});
