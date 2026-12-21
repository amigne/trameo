import { describe, expect, it } from "vitest";
import { ShownError, shownMessage } from "./shown-error.ts";

describe("messages shown for a caught error (#557)", () => {
  it("shows a message written for the reader", () => {
    expect(shownMessage(new ShownError("“a.png” is too large."), "Refused.")).toBe(
      "“a.png” is too large.",
    );
  });

  it("hides internal messages behind the fallback", () => {
    expect(shownMessage(new TypeError("Failed to fetch"), "Refused.")).toBe("Refused.");
    expect(shownMessage(new SyntaxError("Unexpected token <"), "Refused.")).toBe("Refused.");
    expect(shownMessage(new Error("too many properties"), "Refused.")).toBe("Refused.");
    expect(shownMessage("png", "Refused.")).toBe("Refused.");
    expect(shownMessage(new ShownError(""), "Refused.")).toBe("Refused.");
  });
});
