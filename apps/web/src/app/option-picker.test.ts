import type { OptionRecord } from "@trameo/workspace";
import { describe, expect, it } from "vitest";
import { creatableName, enterChoice, matchingOptions, pickOption } from "./option-picker.ts";

const options = [
  { id: "a", name: "Alpha", color: "blue" },
  { id: "b", name: "Bêta", color: "green" },
] as unknown as OptionRecord[];

describe("option picker", () => {
  it("filters options by name, ignoring case and accents", () => {
    expect(matchingOptions(options, "beta").map((o) => o.id)).toEqual(["b"]);
    expect(matchingOptions(options, "  ").map((o) => o.id)).toEqual(["a", "b"]);
  });

  it("offers to create only a name that is not taken", () => {
    expect(creatableName(options, "Gamma")).toBe("Gamma");
    expect(creatableName(options, "alpha")).toBeNull();
    expect(creatableName(options, "   ")).toBeNull();
  });

  it("Enter picks the first matching option, or creates a new one", () => {
    expect(enterChoice(options, "Alp")).toEqual({ kind: "create", name: "Alp" });
    expect(enterChoice(options, "alpha")).toEqual({ kind: "pick", id: "a" });
    expect(enterChoice(options, "")).toEqual({ kind: "pick", id: "a" });
    expect(enterChoice([], "")).toBeNull();
  });

  it("clears the search field after picking an existing option (#388)", () => {
    expect(pickOption([], "a", true)).toEqual({ value: ["a"], query: "" });
    expect(pickOption(["a"], "b", true)).toEqual({ value: ["a", "b"], query: "" });
    expect(pickOption(["a"], "a", true)).toEqual({ value: undefined, query: "" });
    expect(pickOption([], "a", false)).toEqual({ value: "a", query: "" });
    expect(pickOption(["a"], "a", false)).toEqual({ value: undefined, query: "" });
  });
});
