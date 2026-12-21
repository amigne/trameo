/** Synced and server strings that name a key of `Object.prototype` (#541). */
import { describe, expect, it } from "vitest";
import { choiceLabel, entryDescription, entryLabel, settingLabel } from "./automation-labels.ts";
import { serverMessage } from "./errors.ts";
import { itemKindLabel } from "./labels.ts";
import { listColumnName } from "./list-columns.ts";

const NAMES = Object.getOwnPropertyNames(Object.prototype);

describe("keys of Object.prototype (#541)", () => {
  it("have no label of their own", () => {
    for (const name of NAMES) {
      expect(itemKindLabel(name), name).toBe(itemKindLabel("unknown-kind"));
      expect(listColumnName(name, null), name).toBe(name);
      expect(entryLabel(name, "fallback"), name).toBe("fallback");
      expect(entryDescription(name, "fallback"), name).toBe("fallback");
      expect(settingLabel("core.x", name, "fallback"), name).toBe("fallback");
      expect(choiceLabel("core.x", name), name).toBe(name);
      expect(serverMessage(name, {}, "Detail"), name).toBe("Detail");
    }
  });
});
