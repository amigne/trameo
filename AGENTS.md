# Development rules

For everyone who works on this repository, people and coding agents alike.

## The project

Trameo is a local-first, self-hosted application for notes and knowledge: a server (Python, FastAPI, PostgreSQL), a web app (React) and native clients for Windows and Android (Tauri). Documents are Yjs documents, edited offline and synced through the server.

| Path            | Content                                                                                         |
| --------------- | ----------------------------------------------------------------------------------------------- |
| `server/`       | Python package `trameo`: API, sync, background jobs, migrations                                 |
| `apps/web/`     | The web app                                                                                     |
| `apps/desktop/` | The Windows and Android clients                                                                 |
| `apps/addon/`   | The browser add-on for Firefox and Chromium                                                     |
| `packages/`     | Shared TypeScript: editor, tree of pages, sync, interface kit, generated API client, module API |
| `extensions/`   | Extension modules; `progress` is the reference one                                              |
| `fixtures/`     | Cases checked by both the server and the web app                                                |
| `deploy/`       | Caddy and the image of the web app                                                              |
| `scripts/`      | Version, documentation checks, screenshots, end-to-end scenarios                                |
| `docs/`         | [Architecture](docs/architecture.md), release notes, technical guides                           |
| `docs/users/`   | User documentation, in English and French                                                       |
| `specs/`        | [Decisions (ADRs)](specs/adr/), and the [layout of the repository](specs/README.md)             |

The code stays in these directories: there is no `src/` at the root. Read the architecture before a change that crosses modules, and add an ADR (next number, same format) for a decision that is costly to go back on.

## Rules

- **When in doubt, ask** the maintainer. Do not guess what an ambiguous or incomplete request means.
- **No secret** (password, token, private key, `.env` file…) in the repository, the issues, the pull requests or the CI logs.
- **Never without the maintainer's explicit approval**: a force push, a rewrite of pushed history, or a deletion of data. Deleting an issue branch once it is merged is allowed.
- **Commit named files**, never `git add -A` or `git commit -a`: a checkout may hold someone else's work.
- Code, comments, commit messages, issues, pull requests and development documentation are in **English**.

## Commands

Requirements: [uv](https://docs.astral.sh/uv/) (it installs Python and manages `server/.venv`), Node 26 or later, pnpm and Docker. The native clients also need Rust, and the Android SDK and NDK.

```bash
cp .env.example .env    # then choose POSTGRES_PASSWORD
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres
(cd server && uv sync && uv run trameo serve --reload --migrate)   # API on :8000, setup code in its log
pnpm install && pnpm dev                                           # interface on :5173
```

### Tests

Run them all before pushing. They must all pass, with no finding of medium severity or higher. `.github/workflows/ci.yml` is the reference.

| Scope                                      | Commands                                                                                                                                                                                       |
| ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Server (`server/`)                         | `uv run ruff check . ../extensions` · `uv run ruff format --check . ../extensions` · `uv run mypy` · `uv run mypy ../extensions/progress/python/src` · `uv run lint-imports` · `uv run pytest` |
| TypeScript                                 | `pnpm lint` · `pnpm typecheck` · `pnpm test` · `pnpm build`                                                                                                                                    |
| Messages and guide                         | `pnpm messages:check` · `pnpm docs:check`                                                                                                                                                      |
| Scripts                                    | `node --test scripts/bump-version.test.mjs` · `node --test scripts/security-audit/findings.test.mjs` · `node scripts/bump-version.mjs --check`                                                 |
| Native clients (`apps/desktop/src-tauri/`) | `cargo fmt --check` · `cargo clippy --locked --all-targets -- -D warnings` · `cargo test --locked`, after `pnpm build`                                                                         |
| Security                                   | `scripts/scan-secrets.sh` (secrets in the history) · the dependency audit, see [docs/security-audit.md](docs/security-audit.md#locally)                                                        |

`uv run pytest` starts PostgreSQL in a container. A few backup tests are skipped when [age](https://github.com/FiloSottile/age) is not installed; the CI runs them.

CodeQL (`.github/workflows/codeql.yml`) analyzes the whole code on every push and pull request, and every week from the default branch. It runs on GitHub only. A finding of medium severity or higher fails the run; its log gives their number, and maintainers read them in the Security tab, never in public. A real vulnerability follows [the private process](#vulnerabilities). A false positive is dismissed there, with its reason.

The secret scan reads every commit of the branch and hides the values it finds. A false positive is accepted by its fingerprint in `.gitleaksignore`. A real secret is revoked at once and reported privately, like a [vulnerability](#vulnerabilities): removing it is not enough, since it stays in the history.

After a change to the API, run `pnpm api:generate` and commit the files it writes. A new migration also needs the expected revision updated in `server/tests/test_api.py`.

### End-to-end tests

The scenarios of `scripts/e2e/` drive a browser against a disposable Trameo, never against an instance in use:

```bash
export TRAMEO_URL=http://localhost:18080 TRAMEO_ADMIN_EMAIL=ci@example.org TRAMEO_ADMIN_PASSWORD='a test password'
export POSTGRES_PASSWORD=test TRAMEO_VERSION=e2e TRAMEO_HTTP_PORT=18080 TRAMEO_HTTPS_PORT=18443
docker compose -p trameo-e2e --profile pdf up -d --build --wait
code=$(docker compose -p trameo-e2e logs api | scripts/setup-code.sh)
curl -fsS -H 'Content-Type: application/json' "$TRAMEO_URL/api/v1/auth/setup" \
  -d "{\"setup_code\":\"$code\",\"email\":\"$TRAMEO_ADMIN_EMAIL\",\"name\":\"CI\",\"password\":\"$TRAMEO_ADMIN_PASSWORD\"}"
pnpm exec playwright-core install chromium firefox webkit
node scripts/e2e/title-focus.mjs    # one scenario; the CI runs them one after the other
docker compose -p trameo-e2e --profile pdf down -v
```

When the browsers miss system libraries, run the scenarios in the image `mcr.microsoft.com/playwright`, in the version of `playwright-core`.

## Branches

| Branch                               | Role                                                                                         |
| ------------------------------------ | -------------------------------------------------------------------------------------------- |
| `master`                             | Published versions. Default branch of the repository: always give the base of a pull request |
| `dev`                                | Next version, once complete                                                                  |
| `dev-X.Y.Z`                          | Version in development, created from `dev`                                                   |
| `issue/<number>-<short-description>` | One issue, created from `dev-X.Y.Z` and deleted once merged                                  |

Pull requests are not stacked: each one targets the version branch.

## Issues

Every change starts with an issue. It carries at least:

- `target:X.Y.Z`, the version that will hold it (except `priority:information`);
- `priority:critical`, `priority:high`, `priority:medium`, `priority:low` or `priority:information`.

And, when they apply: `bug`, `security`, `enhancement` or `feature` for its type; `frontend`, `backend`, `ci`, `docs`, `docker`… for its component; `epic` for an issue that groups others.

A `priority:information` issue is left to the maintainer, who decides what to do with it. It does not block a release.

### Vulnerabilities

A vulnerability of Trameo **never** goes in a public issue, pull request, branch name or commit message. It gets a private GitHub security advisory, which replaces the issue and holds its severity. The fix is prepared in the temporary private fork of the advisory. The CI does not run there: run every test locally, then check the CI after the merge. The commits and the pull request neither describe the vulnerability nor carry a number. The advisory is published only after the release that fixes it.

**Exception**: a vulnerability that touches **no published version** (the code that holds it is only in a development branch) may be handled in a public issue, with its branch and its pull request, like any other change. Check it first against the published versions, hotfixes included; in doubt, use an advisory. The issue carries `security` and the `target` of the version in development, and it **must be fixed before the next publication**, whatever its severity: no version, pre-release included, is published while it is open.

### Dependency updates

Each batch proposed by Dependabot gets an issue for the version in development, handled like any other in a branch from `dev-X.Y.Z`. The pull request of Dependabot, which targets `dev`, is not merged: it is closed once the update is done.

## Commits and pull requests

The first line of a commit and the title of a pull request follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `test:`, `ci:`, `refactor:`, `chore:`…) and end with the number of the issue: `feat: add a login form (#12)`. This includes the pull requests of a release: `chore: release X.Y.Z (#123)`. The only exception is the fix of a private advisory. Merge commits take the title of their pull request.

## Life of an issue

1. Create `issue/<number>-<short-description>` from `dev-X.Y.Z`. If `dev-X.Y.Z` does not exist yet, create it from `dev` and set the version to `X.Y.Z-dev`.
2. Make the change, with its tests and its documentation.
3. Run every test.
4. Commit and push.
5. Check the CI of the push. If it fails, fix the problem and go back to step 3.
6. Open a pull request to `dev-X.Y.Z`.
7. Check the CI of the pull request, in the same way.
8. Merge it, and close the issue: GitHub only closes issues by itself on a merge into `master`.
9. Delete the branch, locally and on GitHub.

After three failures of the CI on the same issue, put it on hold, go on with the next ones, and present the open questions together at the end. A pull request with a failed CI is never merged.

## Documentation

- **Development** documentation (this file, `docs/`, `specs/`) is in English.
- **User** documentation is in `docs/users/en/` and `docs/users/fr/`, kept aligned. A visible change updates both in the same pull request, screenshots included. Its conventions are in [docs/users/CONTRIBUTING.md](docs/users/CONTRIBUTING.md).

## Versions

Trameo follows [SemVer](https://semver.org/). `VERSION` is the single source of truth; the other files that carry the version are written with it, and the CI checks that they agree:

```bash
node scripts/bump-version.mjs 1.2.0-dev    # when dev-1.2.0 is created
node scripts/bump-version.mjs 1.2.0        # for the release; also adds it to the list of releases
node scripts/bump-version.mjs --check
```

The server writes `1.2.0-dev` as `1.2.0.dev0` (PEP 440).

## Release

Only on the maintainer's decision, once every issue of `X.Y.Z` is done. Each step needs a green CI.

1. When `X.Y.Z` adds several database migrations, [merge them into one](#merging-the-migrations), in an issue handled like any other.
2. Audit the quality and security of the whole project. Each finding becomes an issue, or a private advisory for a vulnerability ([unless no published version holds it](#vulnerabilities)). Critical, high and medium ones are for `X.Y.Z`, as is every vulnerability that no published version holds; low ones for the next patch version; `priority:information` ones are left to the maintainer.
3. Handle the findings for `X.Y.Z`, then start again at step 1, until an audit finds nothing of medium severity or higher.
4. Open a pull request from `dev-X.Y.Z` to `dev`, and merge it.
5. Create an issue for the release. In its branch, created from `dev`, set the final version, complete `CHANGELOG.md` and write `docs/releases/vX.Y.Z.md`. Merge it into `dev`.
6. Open a pull request from `dev` to `master`, and merge it.
7. Once the CI has passed on the merge commit of `master`, put the tag on it:

   ```bash
   git tag -a vX.Y.Z -m "Trameo X.Y.Z" <commit> && git push origin vX.Y.Z
   ```

8. `.github/workflows/release.yml` checks the tag, `VERSION` and the CI of the commit, then publishes the Docker images, the native clients and the browser add-on, and creates the GitHub release with the notes of `docs/releases/`. Check that it ends well.
9. Check that the user documentation is published in the wiki.
10. Publish the private advisories fixed by the release.

A pre-release (`X.Y.Z-rc.N`) follows the same steps; it only gets its own image tag. After the very first publication, make both packages public once (GitHub, _Packages_, settings of each package, _Change visibility_); servers would otherwise have to sign in to `ghcr.io`.

### Merging the migrations

Migrations added since the previous release become a single one:

- A migration already published, in a release or a hotfix, is never modified.
- The merged migration gives the same schema and transforms the data in the same way as those it replaces. This is tested on a new installation and on an update from the previous release.
- Test instances that already applied the former migrations are corrected without losing data, so that their schema and their revision match. The maintainer names them, and must approve any deletion or reset.

## Hotfix

A hotfix `X.Y.Z+1` corrects the published version `X.Y.Z`, only on the maintainer's decision.

1. Create an issue with `target:X.Y.Z+1`, or a private advisory for a vulnerability.
2. Create `dev-X.Y.Z+1` from `master`, not from `dev`, and set the version to `X.Y.Z+1-dev`. If this branch already exists, ask the maintainer.
3. Handle the issue as usual.
4. Audit the quality and security of the fix only.
5. In that branch, complete `CHANGELOG.md` and the release notes, and set the version to `X.Y.Z+1`.
6. Open a pull request from `dev-X.Y.Z+1` straight to `master`, and merge it once the CI is green.
7. Tag, release and wiki, as for a release.
8. Merge `master`, by pull request, into `dev` and into each `dev-*` branch in progress. They keep their own version.
9. Move the other issues planned for `X.Y.Z+1` to the next version.
