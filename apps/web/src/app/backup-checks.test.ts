import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { backupCheckLabel, isKnownBackupCheck } from "./labels.ts";

describe("checks of a backup proof (#556)", () => {
  it("names every check the server writes", () => {
    for (const name of ["manifest", "dump", "restore", "key", "sealing", "restauration"]) {
      expect(backupCheckLabel(name)).not.toBe("");
    }
    expect(backupCheckLabel("restauration")).toBe(backupCheckLabel("restore"));
    expect(backupCheckLabel("key")).toBe("key");
    expect(backupCheckLabel("something new")).toBe("something new");
    expect(backupCheckLabel("constructor")).toBe("constructor");
  });

  it("knows the names written by the server", () => {
    const run = readFileSync(
      new URL("../../../../server/src/trameo/backup/run.py", import.meta.url),
      "utf8",
    );
    const written = [...run.matchAll(/checks\.add\(\s*"([^"]+)"/g)].map((m) => m[1] ?? "");
    expect(written.length).toBeGreaterThan(5);
    expect(written.filter((name) => !isKnownBackupCheck(name))).toEqual([]);
  });
});
