# ADR 0012 — A backup that proves itself

- **Status**: accepted
- **Date**: 2026-12-01
- Completed by [ADR 0047](0047-backup-encryption.md) (encryption at rest, amigne/trameo#295).

## Context

V1 promises a self-hosted server "with backup": "restore tested automatically, alert on failure". A backup that has never been restored proves nothing.

All of Trameo's data lives in two places (ADR 0003, ADR 0008):

- **PostgreSQL**: accounts, workspaces, permissions, Yjs documents, file metadata, import tracking;
- **the `files` volume**: the content of attached files, stored by hash (`sha256/ab/cd/<empreinte>`). A file there never changes.

One does not go without the other: the database refers to files by their hash.

This is about backing up **the instance**, to bring it back after a failure, a mistake or a change of machine. Exporting a workspace to another instance is a different need ([amigne/trameo#11](https://github.com/amigne/trameo/issues/11)).

## Decision

### Content and layout

The `backups` volume (`TRAMEO_BACKUPS_DIR`, `/data/backups`) contains:

```
backups/
  blobs/sha256/ab/cd/<empreinte>   attached files, shared by all backups
  2026-12-01T033000Z/
    db.dump          pg_dump in "custom" format (compressed)
    manifest.json    versions, dump hash, counts, expected files
    verification.json result of the proof
  state.json         last alert sent (to avoid repeating it)
```

- **Shared attached files.** Since a file never changes, each backup only copies the new ones. The hash is recomputed during the copy: a damaged file on the instance's disk is detected, not copied.
- **The files are authoritative, not the database.** The backup history is read from the folders, not from a table. Restoring the database therefore does not "forget" the backups made since.
- **Off the machine**: the folder only grows (immutable files, dated folders), which suits `rsync`, `restic` or a network mount. Copying it elsewhere remains the administrator's job, and the guide explains it.

### A consistent image

The backup opens a `REPEATABLE READ` transaction and exports its snapshot (`pg_export_snapshot()`). Within that same image:

- it counts the rows of the main tables;
- it records the list of expected files (`blobs`: hash and size);
- `pg_dump --snapshot=…` writes the dump.

Counts, file list and dump therefore describe exactly the same state, even while people are writing. Copying the files follows the dump. An expected file cannot disappear in the meantime: cleanup only deletes after 30 days without a reference (ADR 0008).

### The proof

Right after each backup, then on demand, the worker:

1. checks the dump's hash;
2. creates a throwaway database (`trameo_verif_<hasard>`) on the same PostgreSQL server and restores the dump into it with `pg_restore --exit-on-error`;
3. checks the restored database:
   - same schema version (Alembic) as the manifest;
   - same counts, table by table;
   - Yjs documents rebuilt (latest snapshot and updates): all of them up to 1,000 documents, otherwise a sample of 1,000 that always includes the root document of each workspace. The content of each page is read back as on export;
4. checks the files:
   - each expected file is present with the right size;
   - the hash is recomputed for the files copied in this backup, and for a sample of 50 older ones (disk wear). A damaged file is removed from the folder, so that the next backup copies it again from the instance;
5. drops the throwaway database, whatever happens.

The result is written to `verification.json`. A backup is only "good" if its proof succeeded.

The PostgreSQL account must have the right to create a database, which the account of the official image has.

### Scheduling, retention, alerts

- **When**: every day at 3:30 (`TRAMEO_BACKUP_CRON`, cron format, UTC time), by the worker. Only one backup runs at a time. An administrator can also start one from the interface or with `trameo backup run`.
- **Retention**: the last 14 proven backups are kept (`TRAMEO_BACKUP_KEEP`). A failed backup is deleted as soon as a more recent one is proven. The last proven backup is never deleted. Attached files that no kept backup expects are then removed from the folder.
- **Alerts**:
  - by webhook (`TRAMEO_ALERT_WEBHOOK_URL`: JSON `{title, message, status}`, compatible with ntfy, Gotify, Slack or Mattermost through a relay);
  - and/or by email (`TRAMEO_SMTP_*`, `TRAMEO_ALERT_EMAIL`).

  An alert is sent:
  - when a backup or its proof fails;
  - when no proven backup is less than 36 hours old (`TRAMEO_BACKUP_MAX_AGE_HOURS`), which also covers a stopped worker, checked every hour;
  - when everything is back to normal.

  The same problem is only reported once a day.

- **In the interface**: the administration window shows the state, the list of backups and their proof, and a "Back up now" button. A banner warns administrators when the state is not good.

### Restore

`trameo backup restore <nom>`, with the API and the worker stopped (the guide gives the Docker commands):

1. checks the dump's hash and the presence of the expected files;
2. restores the database in one transaction (`pg_restore --clean --if-exists --single-transaction`);
3. copies missing attached files back into the `files` volume.

The `--yes` option is mandatory: without it, the command describes what it will replace and stops.

## Consequences

- The server image ships the PostgreSQL client of the same major version as the server (19), from PostgreSQL's official repository. Changing PostgreSQL's major version will require changing both together.
- The `backups` volume is mounted in the worker (read and write) and in the API (read-only, for the state).
- The proof briefly doubles the database's space on the PostgreSQL server.
- A backup on the same disk does not protect against a failure of that disk: the guide insists on copying it elsewhere.

## Rejected options

- **Copying PostgreSQL's files or `pg_basebackup`**: tied to the exact server version. A logical dump restores on a newer version, and can be checked table by table.
- **Backup history in a table**: a restore would replace it with the one from the backed-up day.
- **One tar archive per backup**: each backup would copy all attached files again, which make up most of the volume.
- **Checking by reading the dump without restoring it** (`pg_restore --list`): does not prove that it restores.
- **On-demand backup only**: the one you forget to make is the one that is missing.
