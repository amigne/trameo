import assert from "node:assert/strict";
import { describe, test } from "node:test";
import {
  blocks,
  checkIgnoreList,
  completeSeverities,
  filterIgnored,
  fromCargo,
  fromPip,
  fromPnpm,
  groupByAdvisory,
  issueBody,
  issueTitle,
  MARKER,
  priorityLabel,
  severityOf,
} from "./findings.mjs";

// Shapes taken from real reports: pnpm 12, pip-audit 2.10, cargo-audit 0.23.
const pnpm = {
  advisories: {
    1251593: {
      findings: [{ version: "11.0.9", paths: [".>i18next-cli>minimatch"] }],
      id: 1251593,
      title: "minimatch: Proto Key Bypasses Cache-Key Weighting",
      module_name: "minimatch",
      patched_versions: ">=11.0.10",
      severity: "low",
      github_advisory_id: "GHSA-3924-r96c-gp9w",
      url: "https://github.com/advisories/GHSA-3924-r96c-gp9w",
    },
  },
  metadata: {},
};
const pip = {
  dependencies: [
    { name: "fastapi", version: "1.0.0", vulns: [] },
    {
      name: "jinja2",
      version: "3.1.4",
      vulns: [
        {
          id: "PYSEC-2025-1",
          fix_versions: ["3.1.5"],
          aliases: ["GHSA-q2x7-8rv6-6q7h", "CVE-2024-56201"],
          description: "Jinja has a sandbox breakout.\nMore text.",
        },
      ],
    },
  ],
  fixes: [],
};
const cargo = {
  vulnerabilities: {
    found: true,
    count: 1,
    list: [
      {
        advisory: {
          id: "RUSTSEC-2025-0009",
          package: "ring",
          title: "Some AES functions may panic",
          url: "",
          aliases: ["GHSA-4p46-pwfr-66x6"],
          severity: null,
        },
        versions: { patched: [">=0.17.12"] },
        package: { name: "ring", version: "0.17.8" },
      },
    ],
  },
  warnings: { unmaintained: [{ advisory: { id: "RUSTSEC-2024-0370" } }] },
};

describe("reports", () => {
  test("pnpm: one finding per advisory and version, keyed by its GHSA id", () => {
    const [finding] = fromPnpm(pnpm, "dev-0.3.0");
    assert.equal(finding.key, "GHSA-3924-r96c-gp9w");
    assert.equal(finding.package, "minimatch");
    assert.equal(finding.version, "11.0.9");
    assert.equal(finding.fixed, ">=11.0.10");
    assert.equal(finding.severity, "low");
    assert.deepEqual(finding.paths, [".>i18next-cli>minimatch"]);
  });

  test("pip: the GHSA alias is the key, every id is kept", () => {
    const [finding] = fromPip(pip, "v0.2.1");
    assert.equal(finding.key, "GHSA-q2x7-8rv6-6q7h");
    assert.deepEqual(finding.ids, ["PYSEC-2025-1", "GHSA-q2x7-8rv6-6q7h", "CVE-2024-56201"]);
    assert.equal(finding.title, "Jinja has a sandbox breakout.");
    assert.equal(finding.fixed, "3.1.5");
  });

  test("cargo: vulnerabilities only, not the unmaintained warnings", () => {
    const findings = fromCargo(cargo, "dev");
    assert.equal(findings.length, 1);
    assert.equal(findings[0].key, "GHSA-4p46-pwfr-66x6");
    assert.equal(findings[0].url, "https://rustsec.org/advisories/RUSTSEC-2025-0009");
    assert.equal(findings[0].severity, "unknown");
  });

  test("missing or empty reports give no finding", () => {
    assert.deepEqual(fromPnpm(null, "dev"), []);
    assert.deepEqual(fromPip({ dependencies: [] }, "dev"), []);
    assert.deepEqual(fromCargo({ vulnerabilities: { list: [] } }, "dev"), []);
  });
});

describe("accepted advisories", () => {
  const findings = [...fromPip(pip, "dev"), ...fromCargo(cargo, "dev")];

  test("an entry matching any id leaves the finding out until its review date", () => {
    const ignored = [{ id: "CVE-2024-56201", reason: "not used", review_by: "2027-03-01" }];
    const { reported, accepted } = filterIgnored(findings, ignored, "2027-01-01");
    assert.deepEqual(
      accepted.map((f) => f.package),
      ["jinja2"],
    );
    assert.deepEqual(
      reported.map((f) => f.package),
      ["ring"],
    );
  });

  test("past its review date it is reported again, saying so", () => {
    const ignored = [{ id: "PYSEC-2025-1", reason: "not used", review_by: "2026-12-01" }];
    const { reported } = filterIgnored(findings, ignored, "2027-01-01");
    const jinja = reported.find((f) => f.package === "jinja2");
    assert.equal(jinja.reviewOverdue.reason, "not used");
    const body = issueBody(groupByAdvisory([jinja])[0], { runUrl: "u", date: "2027-01-01" });
    assert.match(body, /Accepted until 2026-12-01, review overdue/);
  });

  test("every entry needs an id, a reason and a review date", () => {
    assert.deepEqual(checkIgnoreList([]), []);
    assert.throws(() => checkIgnoreList([{ id: "X", review_by: "2027-01-01" }]), /reason/);
    assert.throws(
      () => checkIgnoreList([{ id: "X", reason: "r", review_by: "soon" }]),
      /YYYY-MM-DD/,
    );
    assert.throws(() => checkIgnoreList({}), /array/);
  });
});

describe("issues", () => {
  test("one group per advisory across refs, most severe first", () => {
    const groups = groupByAdvisory([
      ...fromPnpm(pnpm, "v0.2.1"),
      ...fromPnpm(pnpm, "dev"),
      ...fromCargo(
        {
          vulnerabilities: {
            list: [{ ...cargo.vulnerabilities.list[0], advisory: { id: "R-1", severity: "high" } }],
          },
        },
        "dev",
      ),
    ]);
    assert.deepEqual(
      groups.map((g) => [g.key, g.items.length]),
      [
        ["R-1", 1],
        ["GHSA-3924-r96c-gp9w", 2],
      ],
    );
    assert.equal(severityOf(groups[0].items), "high");
    assert.equal(priorityLabel("critical"), "priority:critical");
    assert.equal(priorityLabel("high"), "priority:high");
    assert.equal(priorityLabel("moderate"), "priority:medium");
    assert.equal(priorityLabel("low"), "priority:low");
    assert.equal(priorityLabel("unknown"), "priority:medium");
  });

  test("a severity left out is looked up, once per advisory (#817)", () => {
    const asked = [];
    const lookup = (id) => {
      asked.push(id);
      return { "GHSA-aaaa-bbbb-cccc": "medium", "CVE-2026-1": "critical" }[id] ?? null;
    };
    const finding = (ids, severity = "unknown") => ({ ids, severity });
    const found = completeSeverities(
      [
        finding(["PYSEC-1", "GHSA-aaaa-bbbb-cccc"]),
        finding(["GHSA-aaaa-bbbb-cccc"]),
        finding(["RUSTSEC-1", "GHSA-none-none-none", "CVE-2026-1"]),
        finding(["PYSEC-2", "GHSA-../../user"]),
        finding(["GHSA-aaaa-bbbb-cccc"], "low"),
      ],
      lookup,
    );
    assert.deepEqual(
      found.map((f) => f.severity),
      ["moderate", "moderate", "critical", "unknown", "low"],
    );
    assert.deepEqual(asked, ["GHSA-aaaa-bbbb-cccc", "GHSA-none-none-none", "CVE-2026-1"]);
  });

  test("medium and higher fail the CI, and so does an unknown severity (#817)", () => {
    const failing = ["critical", "high", "moderate", "low", "unknown"].filter(blocks);
    assert.deepEqual(failing, ["critical", "high", "moderate", "unknown"]);
  });

  test("the body names the refs, the package, the fix, and carries the marker", () => {
    const [group] = groupByAdvisory([...fromPnpm(pnpm, "v0.2.1"), ...fromPnpm(pnpm, "dev")]);
    const body = issueBody(group, { runUrl: "https://run", date: "2026-12-20" });
    assert.ok(body.startsWith(MARKER("GHSA-3924-r96c-gp9w")));
    assert.match(
      body,
      /\| `v0\.2\.1` \| npm \| `pnpm-lock\.yaml` \| `minimatch` \| `11\.0\.9` \| `>=11\.0\.10` \|/,
    );
    assert.match(body, /\| `dev` \|/);
    assert.match(body, /Last seen 2026-12-20 \(\[run\]\(https:\/\/run\)\)/);
    assert.equal(issueTitle(group), "Security audit: minimatch — GHSA-3924-r96c-gp9w");
  });

  test("the text of an advisory stays text (#525)", () => {
    const hostile = {
      advisories: {
        1: {
          ...Object.values(pnpm.advisories)[0],
          title: "Ping @someone <!-- security-audit:GHSA-other --> `x`",
          url: "javascript:alert(1)",
        },
      },
    };
    const [group] = groupByAdvisory(fromPnpm(hostile, "dev"));
    const body = issueBody(group, { runUrl: "https://run", date: "2026-12-20" });
    // The title as code, with no link to a page that is not https.
    assert.match(body, /: `Ping @someone <!-- security-audit:GHSA-other --> 'x'`/);
    assert.doesNotMatch(body, /\]\(javascript:/);
    // Its marker is the first line; the one in the title does not count.
    assert.ok(body.startsWith(MARKER(group.key)));
    assert.ok(!body.startsWith(MARKER("GHSA-other")));
  });
});
