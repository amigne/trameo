# Backing up and restoring a Trameo instance

Every night Trameo backs up the whole instance: accounts, workspaces, pages, permissions and attached files. Each backup is at once **restored into a throwaway database and checked**. A backup is marked "proven" only if that restore succeeded. If a backup fails, or if no proven backup is less than 36 hours old, an alert goes out.

This guide is for the person who runs the instance. The choices are explained in [ADR 0012](adr/0012-sauvegarde.md) and, for encryption, [ADR 0047](adr/0047-backup-encryption.md). [Version française](sauvegarde.md).

> To move a single workspace to another instance, a backup is not the tool: see [amigne/trameo#11](https://github.com/amigne/trameo/issues/11).

## 1. What is backed up, and where

The worker writes into the Docker volume `backups` (`/data/backups` in the container):

```
backups/
  blobs/sha256/…              attached files, shared by all the backups
  2026-12-01T033000Z/
    db.dump                   PostgreSQL database (pg_dump, compressed)
    db.dump.sealed            the same, encrypted (encrypted backups, see section 5)
    manifest.json             content, counts, digests
    verification.json         result of the proof
```

- The **database** is backed up whole, in a consistent snapshot even while people write.
- **Attached files** are copied only once: a backup copies only the new ones.
- The **14 latest proven backups** are kept. Failures are removed as soon as a more recent backup is proven.

## 2. Settings

In the `.env` file, next to `docker-compose.yml`:

| Variable                         | Default            | Role                                                  |
| -------------------------------- | ------------------ | ----------------------------------------------------- |
| `TRAMEO_BACKUP_CRON`             | `30 3 * * *`       | time of the daily backup (cron format, **UTC**)       |
| `TRAMEO_BACKUP_KEEP`             | `14`               | number of proven backups kept                         |
| `TRAMEO_BACKUP_MAX_AGE_HOURS`    | `36`               | age beyond which an alert goes out                    |
| `TRAMEO_BACKUP_KEY`              | —                  | secret key encrypting the backups (section 5)         |
| `TRAMEO_BACKUP_PUBLIC_KEY`       | —                  | public key encrypting the backups (section 5)         |
| `TRAMEO_ALERT_WEBHOOK_URL`       | —                  | address receiving the alerts (JSON POST)              |
| `TRAMEO_ALERT_EMAIL`             | —                  | address receiving the alerts by email                 |
| `TRAMEO_SMTP_HOST`, `…_PORT`     | —, `587`           | mail server                                           |
| `TRAMEO_SMTP_USER`, `…_PASSWORD` | —                  | credentials of the mail server                        |
| `TRAMEO_SMTP_FROM`               | `TRAMEO_SMTP_USER` | sender                                                |
| `TRAMEO_SMTP_SECURITY`           | `starttls`         | `starttls` (587), `tls` (465) or `none` (local relay) |

Then:

```bash
docker compose up -d
```

### Alerts

Set up **at least one channel**. Without alerts, a backup failing silently protects from nothing.

An alert goes out:

- when a backup or its proof fails;
- when no proven backup is less than 36 hours old (worker stopped, disk full…);
- when everything is back to normal.

The same problem is reported only once a day.

The webhook receives:

```json
{
  "title": "Backup failed",
  "message": "Backup 2026-12-01T033000Z failed: …",
  "status": "problem"
}
```

`status` is `problem` or `resolved`. This format suits [ntfy](https://ntfy.sh) (`https://ntfy.sh/<topic>`) directly, and Gotify, Slack, Mattermost or Discord through a small relay.

## 3. Following the backups

- **In Trameo**: account menu › **Administration** › **Backups**. It shows the status, the list of backups and the detail of each proof. **Back up now** starts one at once. A **Backup failing** or **Backup late** warning appears in the sidebar for administrators.
- **On the command line**:

  ```bash
  docker compose exec worker trameo backup list
  ```

  ```bash
  docker compose exec worker trameo backup run
  ```

  ```bash
  docker compose exec worker trameo backup verify 2026-12-01T033000Z
  ```

  `run` makes a backup and proves it, showing each check. `verify` proves an existing backup again.

### What the proof checks

| Check          | Verifies                                                                                               |
| -------------- | ------------------------------------------------------------------------------------------------------ |
| dump           | the database file has not changed since the backup (SHA-256 digest)                                    |
| attached files | each one is there with the right size; digest computed again for the new ones and a sample of 50 older |
| restore        | the dump restores without error into a throwaway database, deleted afterwards                          |
| schema         | the version of the restored schema is the backup's                                                     |
| counts         | each table has as many rows as when the backup was made                                                |
| documents      | the documents (up to 1,000) read back, page content included                                           |
| sealing        | encrypted backups only: the database was encrypted, and its clear copy removed                         |

The PostgreSQL account must be able to create a database. It can with the `postgres` image of `docker-compose.yml`.

## 4. Copying the backups off the machine

A backup on the same disk protects neither from a failure of that disk, nor from theft, nor from fire. **Copy the `backups` volume elsewhere**, every day, after the time of the backup.

Its content suits an incremental copy: dated folders and files that never change. A few ways:

- **restic** or **borg** to another server or an object storage (S3, B2…), with encryption;
- **rsync** to a NAS:

  ```bash
  rsync -a --delete /var/lib/docker/volumes/trameo_backups/_data/ nas:/backups/trameo/
  ```

- mount a network share as the `backups` volume in `docker-compose.yml`.

The path of the volume depends on the Docker installation:

```bash
docker volume inspect trameo_backups --format '{{ .Mountpoint }}'
```

## 5. Encrypting the backups

Without a setting, backups are written in clear: whoever reads their copy reads all the content of the instance. With a key, the database and the attached files are encrypted (AES-256-GCM) before they are written into the `backups` volume. This key is separate from `TRAMEO_SECRETS_KEY`.

Two ways, to choose from:

- **a secret key** (`TRAMEO_BACKUP_KEY`): the server encrypts and can read its backups back. Proof and restore work as without encryption. The copy off the machine is protected, not the server itself.
- **a public key** (`TRAMEO_BACKUP_PUBLIC_KEY`): the server encrypts but **cannot read** its backups back. The private key is kept elsewhere (password manager, safe) and given to the server only to restore. Someone who takes the server does not read the backups already made.

Creating the keys:

```bash
docker compose run --rm --no-deps worker trameo backup keys
```

prints a public key (`TRAMEO_BACKUP_PUBLIC_KEY=…`) and its private key (`TRAMEO_BACKUP_PRIVATE_KEY=…`). With `--secret`, a secret key (`TRAMEO_BACKUP_KEY=…`). Put the secret key or the public key in `.env` (only one of them), then `docker compose up -d`. The worker refuses to start if a key is copied wrongly.

> **Losing the key loses the backups encrypted with it.** Keep the secret key, or the private key, **away from the server and from the copy of the backups**, in at least two places. Nobody can read a backup back without it.

What changes:

- while it is made and proven, the database is written in clear in the folder of the backup; it is encrypted, then the clear copy is removed, as soon as the proof ends. Attached files are encrypted as they are copied;
- the proof of a new backup always restores the database into a throwaway database, with either key. The "sealing" check says the database was encrypted;
- `trameo backup verify` on an older backup decrypts and restores with the secret key. With the public key only, it checks the digest of the encrypted file and the presence of the attached files, but does not restore: give the private key for a full proof;
- backups made before the key stay in clear until they are removed. Changing the key: new backups copy the attached files again with the new key; older ones need the older key to be read back.

## 6. Restoring

A restore **replaces the whole database** of the instance with the backup's, and copies back the missing attached files. Everything written after the backup is lost.

1. Choose the backup (preferably an "ok" one, that is proven):

   ```bash
   docker compose exec worker trameo backup list
   ```

2. Stop the API and the worker (the database keeps running):

   ```bash
   docker compose stop api worker caddy
   ```

3. Restore. Without `--yes`, the command describes what it will do and stops:

   ```bash
   docker compose run --rm --no-deps worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   A backup encrypted with the public key needs the private key, given for this command only:

   ```bash
   docker compose run --rm --no-deps -e TRAMEO_BACKUP_PRIVATE_KEY worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   `-e TRAMEO_BACKUP_PRIVATE_KEY` takes the variable from the terminal (for example `read -rs TRAMEO_BACKUP_PRIVATE_KEY && export TRAMEO_BACKUP_PRIVATE_KEY` first): it is not written in `.env`.

4. Start again. The API migrates the database if the backup comes from an older version of Trameo:

   ```bash
   docker compose up -d
   ```

Before restoring, the command checks the digest of the dump and the presence of every expected attached file. If one is missing, it stops without touching anything.

### What devices see after a restore

Each restore gives the instance a new **generation** ([ADR 0019](adr/0019-restore-generation.md)). Devices keep a local copy of their pages; at their next connection, they see that this copy belongs to an earlier generation and **do not send it back** to the server:

- if they hold nothing the backup lacks, they erase their local copy and load the restored state, without asking;
- otherwise, an "The instance was restored" window lists the pages changed since the backup (and the files that had not been sent). "Download (Markdown)" saves the local version of these pages in a file; "Continue" erases the local copy and loads the restored state.

Nothing is merged automatically: the restored state wins. A tab left open, an older version of the app or a device offline during the restore cannot bring the former state back: the server refuses its connection until it is reloaded. Accounts stay signed in, except those whose session was opened after the backup.

### On a new machine

1. Install Trameo as usual (`.env` with the **same** `POSTGRES_PASSWORD` or a new one, it does not matter), without starting it. For encrypted backups, set the same `TRAMEO_BACKUP_KEY` again, or the same `TRAMEO_BACKUP_PUBLIC_KEY` and the private key for the restore.
2. Copy the backups back into the `backups` volume (for example with `restic restore` or `rsync` into the path given by `docker volume inspect`).
3. Start only the database, then restore and start everything:

   ```bash
   docker compose up -d --wait postgres
   ```

   ```bash
   docker compose run --rm --no-deps worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   ```bash
   docker compose up -d
   ```

Accounts, passwords, workspaces and permissions are the backup's.

### Restore drill

The automatic proof restores each backup, but not on a new machine. At least once a year, run the full drill on a test machine, with the copy **off the machine**: it is the only way to know that this copy is complete.

## 7. Common problems

| Message                                        | Cause and solution                                                                                                                                       |
| ---------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pg_dump failed: … server version mismatch`    | PostgreSQL client and server of different major versions; keep `pgvector/pgvector:0.8.7-pg19-trixie` (PostgreSQL 19) with this image                     |
| `permission denied to create database`         | the PostgreSQL account cannot create the throwaway database: give it `CREATEDB`                                                                          |
| `… attached file(s) missing from the instance` | the `files` volume lost files: restore them from an earlier backup                                                                                       |
| `attached files: … damaged` (proof)            | the backups disk damaged a file: it is removed, and the next backup copies it again from the instance (run **Back up now**); check the state of the disk |
| `a backup is already running`                  | wait for the end; a lock older than 6 hours is ignored (worker stopped during a backup)                                                                  |
| `sealed with the key … this instance …`        | the backup was encrypted with another key than the one set: set the former key again to read it back                                                     |
| `… give the private key`                       | backup encrypted with the public key: give `TRAMEO_BACKUP_PRIVATE_KEY` to the restore command                                                            |
| **Backup late**                                | the worker is not running, or the backups fail: `docker compose ps`, then `docker compose logs worker`                                                   |
