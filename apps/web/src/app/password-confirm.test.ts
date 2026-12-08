import { describe, expect, it } from "vitest";
import { confirmationMismatch, showConfirmationMismatch } from "./password-confirm.ts";

describe("confirmationMismatch", () => {
  it("is false while the confirmation is empty (required handles it)", () => {
    expect(confirmationMismatch("secret12", "")).toBe(false);
  });
  it("is false when both values are equal", () => {
    expect(confirmationMismatch("secret12", "secret12")).toBe(false);
  });
  it("is true for a different or partial confirmation", () => {
    expect(confirmationMismatch("secret12", "secret13")).toBe(true);
    expect(confirmationMismatch("secret12", "secr")).toBe(true);
  });
});

describe("showConfirmationMismatch", () => {
  it("stays quiet while the confirmation is a start of the password", () => {
    expect(showConfirmationMismatch("secret12", "secr", false)).toBe(false);
  });
  it("speaks as soon as the confirmation goes wrong", () => {
    expect(showConfirmationMismatch("secret12", "secx", false)).toBe(true);
  });
  it("speaks for a partial confirmation once the field was left", () => {
    expect(showConfirmationMismatch("secret12", "secr", true)).toBe(true);
  });
  it("never speaks when the values match", () => {
    expect(showConfirmationMismatch("secret12", "secret12", true)).toBe(false);
  });
});
