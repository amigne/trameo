# Dependency audit

Two audits check whether a dependency of Trameo, direct or transitive, has a known vulnerability. They share their tools, their parsing and the list of accepted advisories.

- **In the CI** (#817), on every push and pull request: a vulnerability of medium severity or higher fails the run, so that a change cannot bring one in.
- **Every night** (#512): the latest published release and every development branch (`dev` and `dev-*`) are audited again, since advisories are also published after a merge. A finding opens an issue.

## What it audits

| Lockfile                            | Tool          | Scope                                                            |
| ----------------------------------- | ------------- | ---------------------------------------------------------------- |
| `server/uv.lock`                    | `pip-audit`   | every dependency group and extra                                 |
| `pnpm-lock.yaml`                    | `pnpm audit`  | web app, packages and modules, development dependencies included |
| `apps/desktop/src-tauri/Cargo.lock` | `cargo audit` | the native clients (Windows, Android)                            |

`cargo audit` also warns about unmaintained, unsound or yanked crates. These warnings are not reported; only vulnerabilities are.

`pip-audit` and `cargo audit` give no severity: it is looked up in the GitHub advisory database, by the GHSA or CVE id.

## In the CI

The job **Known vulnerabilities of the dependencies** lists each advisory found and fails on a severity of medium, high or critical, or one that stays unknown after the lookup. A low one is only shown as a warning. It opens no issue: raise the package in the same change, or accept the advisory (see below).

An advisory published overnight can make the CI fail on a change that has nothing to do with it. Handle it in an issue of its own first.

## Every night

- Every night at 03:17 UTC (`schedule`), and on demand from the **Actions** tab (**Security audit** › **Run workflow**).
- GitHub runs scheduled workflows from the default branch only: the audit is active once `.github/workflows/security-audit.yml` is on `master`.
- On a pull request that changes the workflow, its script or the ignore list, it runs in **dry-run** mode: the report job prints the issues it would open, and writes nothing.

### What it reports

One issue per advisory, labelled `security` and a priority from its severity:

| Severity                             | Label               |
| ------------------------------------ | ------------------- |
| critical                             | `priority:critical` |
| high                                 | `priority:high`     |
| moderate, unknown (after the lookup) | `priority:medium`   |
| low                                  | `priority:low`      |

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
- `review_by`: a date (`YYYY-MM-DD`). After it, the advisory is reported again, and fails the CI again, saying that its review is overdue.

An entry without a reason or a valid date makes both audits fail.

## Locally

The audit of the CI, on Linux:

```bash
scripts/security-audit/collect.sh . /tmp/audit/local && echo local > /tmp/audit/local/ref.txt
node scripts/security-audit/check.mjs /tmp/audit
```

The issues that the nightly audit would open for the same reports, without writing them:

```bash
node scripts/security-audit/report.mjs /tmp/audit --dry-run
```

Both need `gh`, signed in. The tests: `node --test scripts/security-audit/findings.test.mjs` (also run by the CI).

## Related

- Dependabot alerts and security updates are enabled on the repository. Their pull requests target `master`, the default branch: GitHub offers no setting for the branch of security updates.
- `.github/dependabot.yml` keeps the GitHub Actions and container images up to date, on `dev`.
