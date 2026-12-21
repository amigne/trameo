/** Server error codes the interface can meet are shown in the reader's language (#557). */
import { describe, expect, it } from "vitest";
import { serverMessage } from "./errors.ts";

const CODES: [string, Record<string, unknown>][] = [
  ["already_installed", {}],
  ["automation_invalid", { where: "steps.2.config", message: "a page" }],
  ["automation_invalid", { where: "module", message: "gauges" }],
  ["button_refused", { reason: "not_allowed" }],
  ["comment_not_own", {}],
  ["invalid_comment", {}],
  ["invalid_comment", { max: 10000 }],
  ["notion_error", {}],
  ["page_write_refused", {}],
  ["ambiguous_credentials", {}],
  ["conflict", {}],
];

describe("server error codes (#557)", () => {
  it("have a translated message, not the server's English detail", () => {
    for (const [code, params] of CODES) {
      const text = serverMessage(code, params, "English detail");
      expect(text, code).not.toBe("English detail");
      expect(text, code).toBeTruthy();
    }
  });

  it("name the module an automation cannot use", () => {
    expect(
      serverMessage("automation_invalid", { where: "module", message: "gauges" }, ""),
    ).toContain("gauges");
  });
});
