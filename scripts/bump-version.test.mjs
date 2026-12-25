import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { addRelease, bump, check, FILES, pep440 } from "./bump-version.mjs";

const ROOT = fileURLToPath(new URL("..", import.meta.url));

/** A copy of the files that carry the version. */
function copy() {
  const root = mkdtempSync(join(tmpdir(), "trameo-bump-"));
  for (const { file } of [
    ...FILES,
    { file: "server/src/trameo/build_info.py" },
    { file: ".env.example" },
    { file: "VERSION" },
    { file: "CHANGELOG.md" },
  ]) {
    execFileSync("mkdir", ["-p", join(root, dirname(file))]);
    cpSync(join(ROOT, file), join(root, file));
  }
  return root;
}

describe("bump-version", () => {
  test("writes pre-releases as Python does", () => {
    assert.equal(pep440("1.0.0"), "1.0.0");
    assert.equal(pep440("1.0.0-rc.1"), "1.0.0rc1");
    assert.equal(pep440("1.0.0-dev"), "1.0.0.dev0");
    assert.equal(pep440("1.0.0-dev.3"), "1.0.0.dev3");
  });

  test("writes the version into every file and lists the release once", () => {
    const root = copy();
    try {
      bump(root, "9.8.7", "2030-01-02");
      bump(root, "9.8.7", "2030-01-02");
      for (const { file } of FILES) {
        assert.match(readFileSync(join(root, file), "utf8"), /9\.8\.7/, file);
      }
      const releases = readFileSync(join(root, "server/src/trameo/build_info.py"), "utf8");
      assert.equal(releases.split('("9.8.7", "2030-01-02"),').length, 2);
      assert.match(readFileSync(join(root, ".env.example"), "utf8"), /^TRAMEO_VERSION=9\.8\.7$/m);
    } finally {
      rmSync(root, { recursive: true });
    }
  });

  test("leaves the release list alone for a pre-release", () => {
    const root = copy();
    try {
      bump(root, "9.8.7-rc.2", "2030-01-02");
      assert.match(readFileSync(join(root, "server/pyproject.toml"), "utf8"), /"9\.8\.7rc2"/);
      assert.match(readFileSync(join(root, "apps/web/package.json"), "utf8"), /"9\.8\.7-rc\.2"/);
      assert.doesNotMatch(
        readFileSync(join(root, "server/src/trameo/build_info.py"), "utf8"),
        /9\.8\.7/,
      );
      assert.doesNotMatch(readFileSync(join(root, ".env.example"), "utf8"), /9\.8\.7/);
    } finally {
      rmSync(root, { recursive: true });
    }
  });

  test("writes a version in development everywhere but where releases are listed", () => {
    const root = copy();
    try {
      bump(root, "9.8.7-dev", "2030-01-02");
      const read = (file) => readFileSync(join(root, file), "utf8");
      assert.equal(read("VERSION"), "9.8.7-dev\n");
      for (const { file, server } of FILES) {
        assert.ok(read(file).includes(server ? '"9.8.7.dev0"' : '"9.8.7-dev"'), file);
      }
      assert.doesNotMatch(read("server/src/trameo/build_info.py"), /9\.8\.7/);
      assert.doesNotMatch(read(".env.example"), /9\.8\.7/);
      assert.deepEqual(check(root), []);
      // The release removes the suffix.
      bump(root, "9.8.7", "2030-01-02");
      assert.equal(read("VERSION"), "9.8.7\n");
      // It also needs an entry in the changelog (#824).
      assert.deepEqual(check(root), ["CHANGELOG.md: no entry for 9.8.7"]);
      writeFileSync(join(root, "CHANGELOG.md"), "# Changelog\n\n## [9.8.7] - 2030-01-02\n");
      assert.deepEqual(check(root), []);
    } finally {
      rmSync(root, { recursive: true });
    }
  });

  test("the check names the files that differ from VERSION", () => {
    const root = copy();
    try {
      bump(root, "9.8.7", "2030-01-02");
      writeFileSync(join(root, "VERSION"), "9.8.8\n");
      const problems = check(root);
      assert.equal(problems.length, FILES.length + 3);
      assert.ok(problems.includes("apps/web/package.json: 9.8.7 instead of 9.8.8"));
      writeFileSync(join(root, "VERSION"), "next\n");
      assert.deepEqual(check(root), ['VERSION: "next" is not a version']);
    } finally {
      rmSync(root, { recursive: true });
    }
  });

  test("every file of the repository carries the version of VERSION", () => {
    assert.deepEqual(check(ROOT), []);
  });

  test("refuses what is not a version", () => {
    assert.throws(() => bump(ROOT, "v1.0", "2030-01-02"), /not a version/);
  });

  test("adds a release after the last one", () => {
    const text = 'RELEASES: tuple[tuple[str, str], ...] = (\n    ("0.1.0", "2026-12-07"),\n)\n';
    assert.equal(
      addRelease(`\n${text}`, "0.2.0", "2026-12-14"),
      '\nRELEASES: tuple[tuple[str, str], ...] = (\n    ("0.1.0", "2026-12-07"),\n    ("0.2.0", "2026-12-14"),\n)\n',
    );
  });
});
