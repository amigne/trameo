import { describe, expect, it } from "vitest";
import cases from "../../../fixtures/modules/cases.json" with { type: "json" };
import { ManifestError, parseManifest, supportsApi } from "./index.ts";

describe("shared cases (#226)", () => {
  it.each(cases.manifests)("manifest: $name", ({ manifest, error }) => {
    if (error === null) {
      expect(parseManifest(manifest).id).toBeTruthy();
      return;
    }
    try {
      parseManifest(manifest);
      expect.unreachable("refused");
    } catch (thrown) {
      expect(thrown).toBeInstanceOf(ManifestError);
      expect((thrown as ManifestError).where).toBe(error);
    }
  });

  it.each(cases.ranges)("range “$range” with $version", ({ range, version, ok }) => {
    if (ok === null) expect(() => supportsApi(range, version)).toThrow();
    else expect(supportsApi(range, version)).toBe(ok);
  });
});
