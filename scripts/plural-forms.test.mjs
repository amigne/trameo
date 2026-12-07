import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { sameSingularKeys } from "./plural-forms.mjs";

describe("sameSingularKeys", () => {
  test("reports a singular left as the plural", () => {
    const catalog = {
      "{{count}} pages_one": "{{count}} pages",
      "{{count}} pages_other": "{{count}} pages",
    };
    assert.deepEqual(sameSingularKeys(catalog, new Set()), ["{{count}} pages"]);
  });

  test("accepts a written singular", () => {
    const catalog = {
      "{{count}} pages_one": "{{count}} page",
      "{{count}} pages_other": "{{count}} pages",
    };
    assert.deepEqual(sameSingularKeys(catalog, new Set()), []);
  });

  test("leaves out the keys meant to read like the plural", () => {
    const catalog = {
      "{{count}} unread_one": "{{count}} unread",
      "{{count}} unread_other": "{{count}} unread",
    };
    assert.deepEqual(sameSingularKeys(catalog, new Set(["{{count}} unread"])), []);
  });

  test("ignores keys without plural forms", () => {
    assert.deepEqual(sameSingularKeys({ Save: "Save" }, new Set()), []);
  });
});
