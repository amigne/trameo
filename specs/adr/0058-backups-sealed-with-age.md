# ADR 0058 — Backups sealed with age

- **Status**: accepted
- **Date**: 2026-12-21
- Implements [amigne/trameo#590](https://github.com/amigne/trameo/issues/590). Supersedes the format of [ADR 0047](0047-backup-encryption.md); its other decisions (proof before sealing, files shared between backups) stay.

## Context

ADR 0047 seals backups with a format of its own: chunks under AES-256-GCM, the key of each file derived from a secret key or from an X25519 exchange with a public key.

- With a public key, it is not post-quantum: X25519 falls to Shor's algorithm, and backups are long-lived copies, often off-site ("harvest now, decrypt later").
- Only Trameo can open a sealed backup: a disaster recovery needs a working install of a compatible version.
- It is cryptographic code of our own, to maintain and review.

[age](https://age-encryption.org) is a small, specified and widely reviewed file format. Since 1.3 it has hybrid post-quantum recipients (ML-KEM-768 + X25519, `age1pq1…`); since 1.4, `age-keygen` makes them by default and `age` warns on classic ones.

## Decision

1. **New backups are age files**, for the recipients of `TRAMEO_BACKUP_RECIPIENTS` (separated by commas, spaces or lines). The dump is `db.dump.age`; attached files keep their name `<digest>.<key id>`, the key id naming the set of recipients, so backups sealed for the same recipients share them.
2. **Post-quantum recipients only**: `age1pq1…`, or `age1tagpq1…` for a hardware key. A classic recipient (X25519, P-256) is refused: one weak recipient is enough to open the backup.
3. **The identity reads back.** With `TRAMEO_BACKUP_IDENTITY` (`AGE-SECRET-KEY-PQ-1…`), proof and restore of older backups work as with ADR 0047's secret key; without it, the server seals but cannot read back, as with ADR 0047's public key, and `backup verify` checks digests and sizes. The identity is given only to restore, or set when the administrator accepts that the server reads its backups.
4. **The `age` command, pinned.** The official release (1.4.0) is installed in the server image, checked against its SHA-256 digest; Debian's is older than the post-quantum keys. The content goes through it as a stream; the identity through a pipe (`-i /dev/fd/N`), never on the command line or on disk. Python bindings were set aside: pyrage seals in memory, which does not fit dumps of several gigabytes.
5. **Opened without Trameo**: `age -d -i key.txt db.dump.age > db.dump`, then `pg_restore`. The backup guides give the procedure.
6. **`trameo backup keys`** prints a new post-quantum identity and its recipient (`age-keygen`), and a signing key ([ADR 0062](0062-signed-backups.md)).
7. **The worker refuses to start** on a malformed recipient or identity, an identity without recipients, an identity that is not one of the recipients, or an `age` older than 1.3.
8. **The proof is unchanged** (ADR 0047, point 3): the clear dump is restored into a throwaway database, then sealed, and the clear copy removed.

### Former format

- With recipients set, the former keys (`TRAMEO_BACKUP_KEY`, or `TRAMEO_BACKUP_PUBLIC_KEY` and `TRAMEO_BACKUP_PRIVATE_KEY`) only read back the backups they sealed, until the retention removes them. They no longer conflict with the new settings.
- Without recipients, the former keys still seal new backups, with a deprecation warning at the worker's start, until 0.7.0, which refuses them for sealing (0.6.0 was planned first; postponed so that no server loses its backups by updating, #1175).
- Reading backups in the former format stays until 1.0.0, so that a backup kept off-site can be restored.
- `trameo backup keys` no longer makes keys in the former format.

## Consequences

- A backup outlives Trameo: any `age` 1.3 or later opens it.
- Moving to age copies the attached files again once, sealed for the new recipients; older backups keep theirs until they are removed.
- The server image carries `age` and `age-keygen` (about 11 MB). The CI installs the same release to run the tests that call it.
- A hardware key (`age1tagpq1…`) can seal; reading back then needs its plugin, which the image does not carry: restore with the `age` CLI and the plugin, then `pg_restore`.
