#!/usr/bin/env bash
# Looks for secrets in the history of the current branch, with Gitleaks (#819):
#
#   scripts/scan-secrets.sh
#
# Run by the CI. The values found are never shown. A false positive is accepted by its
# fingerprint, one by one, in .gitleaksignore. A real secret must be revoked, even once
# removed: it stays in the history. Needs Docker.
set -euo pipefail

root=$(git rev-parse --show-toplevel)
# Elsewhere in a worktree: mounted at its own path, where the checkout expects it.
git_dir=$(realpath "$(git rev-parse --git-common-dir)")

docker run --rm --network none -v "$root:$root:ro" -v "$git_dir:$git_dir:ro" -w "$root" \
  ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f \
  git --redact --verbose --no-banner --log-opts=HEAD "$root"
