# Nightly dependency audit

A workflow checks every night whether a dependency of Trameo, direct or transitive, has a known vulnerability (#512). It covers the latest published release and every development branch (`dev` and `dev-*`), so that a fix can go out in a patch release without waiting for a security review.

## What it audits

| Lockfile                            | Tool                | Scope                                                                |
| ----------------------------------- | ------------------- | -------------------------------------------------------------------- |
| `server/uv.lock`                    | `pip-audit`         | every dependency group and extra                                     |
| `pnpm-lock.yaml`                    | `pnpm audit --prod` | production dependencies of the web app, the packages and the modules |
| `apps/desktop/src-tauri/Cargo.lock` | `cargo audit`       | the native clients (Windows, Android)                                |

`cargo audit` also warns about unmaintained, unsound or yanked crates. These warnings open no issue; only vulnerabilities do.

## When it runs

- Every night at 03:17 UTC (`schedule`), and on demand from the **Actions** tab (**Security audit** › **Run workflow**).
- GitHub runs scheduled workflows from the default branch only: the audit is active once `.github/workflows/security-audit.yml` is on `master`.
- On a pull request that changes the workflow, its script or the ignore list, it runs in **dry-run** mode: the report job prints the issues it would open, and writes nothing.

## What it reports

One issue per advisory, labelled `security` and a priority from its severity:

| Severity                                 | Label               |
| ---------------------------------------- | ------------------- |
| critical                                 | `priority:critical` |
| high                                     | `priority:high`     |
| moderate, unknown (pip-audit gives none) | `priority:medium`   |
| low                                      | `priority:low`      |

An unknown severity counts as medium until someone reads the advisory and corrects the label.

The issue names, for each affected ref, the lockfile, the package, its version and the fixed version, with the dependency paths when the tool gives them.

Each issue carries a hidden marker (`<!-- security-audit:GHSA-… -->`), and later runs use it to find the issue again:

- an open issue is updated with the refs found that night;
- a closed issue whose advisory is still found is reopened.

A fix on the development branch alone does not stop the reports while the latest release still has the vulnerable version. Either release the fix, or accept the advisory until the next release.

The advisory is named by its GHSA id when it has one, so one vulnerability found by two tools gives one issue. A night with no finding is silent.

## Accepting a finding

When an advisory does not apply to Trameo (for example the vulnerable function is never called), add it to `.github/security-audit-ignore.json`:

```json
[
  {
    "id": "GHSA-xxxx-xxxx-xxxx",
    "reason": "Only the CLI of the package is affected; Trameo imports its library.",
    "review_by": "2027-06-30"
  }
]
```

- `id`: any id of the advisory, as the issue lists them (GHSA, CVE, PYSEC, RUSTSEC…).
- `reason`: why it does not apply, for the next reader.
- `review_by`: a date (`YYYY-MM-DD`). After it, the advisory is reported again, saying that its review is overdue.

An entry without a reason or a valid date makes the report job fail.

## Locally

The tests of the report: `node --test scripts/security-audit/findings.test.mjs` (also run by the CI).

To see what a run would report, put the reports in one folder per ref, each with a `ref.txt` holding the ref and any of `pip.json`, `pnpm.json` and `cargo.json`. Then run:

```bash
node scripts/security-audit/report.mjs <folder> --dry-run
```

It needs `gh`, signed in, to look for existing issues.

## Related

- Dependabot alerts and security updates are enabled on the repository. Their pull requests target `master`, the default branch: GitHub offers no setting for the branch of security updates.
- `.github/dependabot.yml` keeps the GitHub Actions and container images up to date, on `dev`.
