# ADR 0047 — Encryption of backups at rest

- **Status**: accepted; its format is superseded by [ADR 0058](0058-backups-sealed-with-age.md) (age, post-quantum recipients), kept to read the backups it sealed
- **Date**: 2026-12-13
- Implements [amigne/trameo#295](https://github.com/amigne/trameo/issues/295). Extends the backups of [ADR 0012](0012-backups.md); separate from the master key of the stored secrets ([ADR 0032](0032-ai-providers.md)).

## Context

The daily backups hold the database dump and the attached files in clear. Copied off the server (another disk, object storage), they give all the content of the instance to whoever reads them. The backup must still prove itself by a restore.

## Decision

1. **Two ways, one setting each.** `TRAMEO_BACKUP_KEY`, a secret key: the server seals and reads back, so proofs and restores work as before. `TRAMEO_BACKUP_PUBLIC_KEY`, an X25519 public key: the server seals but cannot read back; the private key (`TRAMEO_BACKUP_PRIVATE_KEY`) is given only to restore, or to prove an older backup again. Setting both is refused. The keys are written with a prefix (`tbk-secret-`, `tbk-public-`, `tbk-private-`) so that a key put in the wrong setting is recognized; the worker refuses to start with a key that does not fit. `trameo backup keys [--secret]` prints new keys.
2. **A small format, `cryptography` only** (already a dependency). A header (magic, way, ephemeral public key, random salt), then chunks of 1 MiB sealed with AES-256-GCM. The key of each file is derived with HKDF-SHA256 from the secret key, or from an X25519 exchange with an ephemeral key, and the salt: never reused. The nonce counts the chunks and the last chunk is marked in the associated data, so a file cut, reordered or changed does not open. The size of a sealed file is known from the clear size, so the presence checks stay cheap. `age` was considered: a second binary to ship, and the same guarantees.
3. **The proof runs on the clear dump, then seals it.** The dump is written in clear in the folder of the backup, proven by a restore into a throwaway database, then sealed (`db.dump.sealed`) and the clear copy removed; a failed backup removes it too. This is the only way for a public-key backup to be proven by a restore. The manifest keeps the digest of the clear dump and of the sealed file, and names the key (`sealed.key_id`, a digest, never the key).
4. **Attached files are sealed when copied**, under `<digest>.<key id>`: they stay shared between the backups sealed with the same key; a new key copies them again; the cleanup keeps what each kept backup names. The clear digest is checked during the copy.
5. **Later proofs** of a sealed backup open it with the secret key (or the given private key) and restore as before; with the public key alone they check the digest of the sealed dump and the presence and size of the files, and say the restore was not run.

## Consequences

- Losing the key loses the backups sealed with it: the guide (`docs/users/en/backup.md`, and its translation) says where to keep it.
- During a backup and its proof (minutes), the dump is in clear on the backups volume.
- Backups made before the key stay in clear until the retention removes them.
- The API reads the backup status without the keys.
