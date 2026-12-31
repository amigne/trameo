# Backing up and restoring a Trameo instance

Every night Trameo backs up the whole instance: accounts, workspaces, pages, permissions and attached files. Each backup is at once _restored into a throwaway database and checked_. A backup is marked "proven" only if that restore succeeded. If a backup fails, or if no proven backup is less than 36 hours old, an alert goes out.

This guide is for the person who runs the instance.

> To move a single workspace to another instance, use an [export](export.md) rather than a backup.

## 1. What is backed up, and where

The worker writes into the Docker volume `backups` (`/data/backups` in the container):

```
backups/
  blobs/sha256/…              attached files, shared by all the backups
  2026-12-01T033000Z/
    db.dump                   PostgreSQL database (pg_dump, compressed)
    db.dump.age               the same, encrypted (encrypted backups, see section 5)
    manifest.json             content, counts, digests
    verification.json         result of the proof
```

- The database is backed up whole, in a consistent snapshot even while people write.
- Attached files are copied only once: a backup copies only the new ones.
- The _14 latest proven backups_ are kept. Failures are removed as soon as a more recent backup is proven.

What a backup does _not_ hold; keep a copy of it elsewhere:

- the `.env` file, with its keys. Without the `TRAMEO_SECRETS_KEY` of the instance, the secrets stored in a restored database cannot be read: keys of the AI providers, settings of the notification channels and of the automations;
- the packages of the [modules](administration.md#modules) installed: they are in the `modules` volume, to copy with the `backups` one (section 4).

## 2. Settings

In the `.env` file, next to `docker-compose.yml`:

| Variable                         | Default            | Role                                                  |
| -------------------------------- | ------------------ | ----------------------------------------------------- |
| `TRAMEO_BACKUP_CRON`             | `30 3 * * *`       | time of the daily backup (cron format, UTC)           |
| `TRAMEO_BACKUP_KEEP`             | `14`               | number of proven backups kept                         |
| `TRAMEO_BACKUP_MAX_AGE_HOURS`    | `36`               | age beyond which an alert goes out                    |
| `TRAMEO_BACKUP_RECIPIENTS`       | —                  | age recipients encrypting the backups (section 5)     |
| `TRAMEO_BACKUP_IDENTITY`         | —                  | age identity reading the backups back (section 5)     |
| `TRAMEO_BACKUP_SIGNING_KEY`      | —                  | key signing the backups (section 5)                   |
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

Set up _at least one channel_. Without alerts, a backup failing silently protects from nothing.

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

- In Trameo: account menu › **Administration** › **Backups**. It shows the status, the list of backups and the detail of each proof. **Back up now** starts one at once. A **Backup failing** or **Backup late** warning appears in the sidebar for administrators.
- On the command line:

  ```bash
  docker compose exec worker trameo backup list
  ```

  ```bash
  docker compose exec worker trameo backup run
  ```

  ```bash
  docker compose exec worker trameo backup verify 2026-12-01T033000Z
  ```

  `run` makes a backup and proves it, showing each check. `verify` proves an existing backup again, and computes the digest of all its attached files.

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

A backup on the same disk protects neither from a failure of that disk, nor from theft, nor from fire. _Copy the `backups` volume elsewhere_, every day, after the time of the backup.

Copy two other things with it, which no backup holds (section 1): the `modules` volume, when modules are installed, and the `.env` file. This file holds keys: keep its copy in a safe place, apart from the backups.

The content of the `backups` volume suits an incremental copy: dated folders and files that never change. A few ways:

- restic or borg to another server or an object storage (S3, B2…), with encryption;
- rsync to a NAS:

  ```bash
  rsync -a --delete /var/lib/docker/volumes/trameo_backups/_data/ nas:/backups/trameo/
  rsync -a --delete /var/lib/docker/volumes/trameo_modules/_data/ nas:/backups/trameo-modules/
  ```

- mount a network share as the `backups` volume in `docker-compose.yml`.

The paths of the volumes depend on the Docker installation:

```bash
docker volume inspect trameo_backups trameo_modules --format '{{ .Mountpoint }}'
```

## 5. Encrypting the backups

Without a setting, backups are written in clear: whoever reads their copy reads all the content of the instance. With recipients, the database and the attached files are encrypted with [age](https://age-encryption.org) before they are written into the `backups` volume, with _post-quantum_ keys. This key is separate from `TRAMEO_SECRETS_KEY`.

An age key has two parts:

- the _recipient_ (`age1pq1…`, in `TRAMEO_BACKUP_RECIPIENTS`): it encrypts. Several recipients can be given, separated by commas: each of their identities opens the backups;
- the _identity_ (`AGE-SECRET-KEY-PQ-1…`, in `TRAMEO_BACKUP_IDENTITY`): it decrypts. Without it, the server encrypts but _cannot read_ its backups back: someone who takes the server does not read the backups already made. Keep it elsewhere (password manager, safe) and give it to the server only to restore; or set it in `.env` so that the proof can restore older backups again, if the server may read its backups.

Creating a key:

```bash
docker compose run --rm --no-deps worker trameo backup keys
```

prints a recipient (`TRAMEO_BACKUP_RECIPIENTS=…`), its identity (`TRAMEO_BACKUP_IDENTITY=…`) and a signing key (see _Signing the backups_ below). Put the recipient in `.env`, then `docker compose up -d`. Only post-quantum recipients are accepted (`age1pq1…`, or `age1tagpq1…` for a hardware key). The worker refuses to start if a key is copied wrongly, or if the identity is not one of the recipients.

> _Losing the identity loses the backups encrypted for it._ Keep it _away from the server and from the copy of the backups_, in at least two places. Nobody can read a backup back without it.

What changes:

- while it is made and proven, the database is written in clear in the folder of the backup; it is encrypted (`db.dump.age`), then the clear copy is removed, as soon as the proof ends. Attached files are encrypted as they are copied;
- the proof of a new backup always restores the database into a throwaway database, with or without the identity. The "sealing" check says the database was encrypted;
- `trameo backup verify` on an older backup decrypts and restores it with the identity. Without it, it checks the digest of the encrypted file and the presence of the attached files, but does not restore: give the identity for a full proof;
- backups made before the recipients stay in clear until they are removed. `verify` and `restore` refuse them: check that the backup is yours, then add `--allow-clear`. Changing the recipients: new backups copy the attached files again for the new recipients; older ones need their own identity to be read back.

### Signing the backups

Encryption hides the content of a backup; it does not prove who made it. A restore or a proof runs what a backup contains, so someone who can write where the backups are kept could slip one of their own there. With a signing key, Trameo recognizes its own backups and refuses the others.

`trameo backup keys` also prints this key (`TRAMEO_BACKUP_SIGNING_KEY=…`). Put it in `.env`, then `docker compose up -d`. It works with or without encryption, and can be used alone.

- every new backup is signed. `verify` and `restore` refuse a backup that is not signed with this key, or that was changed since;
- backups made before the key are not signed. Check that the backup is yours, then add `--allow-unsigned`;
- _keep a copy of the key with the identity_, away from the server and from the copy of the backups. A new server needs it to recognize the backups. Losing it loses nothing: `--allow-unsigned` still restores them;
- whoever holds the key can sign a backup: create a new one if it may have leaked.

Without a signing key, or before `--allow-unsigned`:

- let only the server write in the `backups` volume and in its copy; prefer a destination that refuses to change or delete what is already there;
- restore only a copy that nobody else could change.

### Opening a backup without Trameo

Each encrypted file is a standard age file: [age](https://age-encryption.org) 1.3 or later opens it on any machine. With the identity in `key.txt`:

```bash
age -d -i key.txt db.dump.age > db.dump
```

```bash
pg_restore --no-owner --dbname=trameo db.dump
```

An attached file `blobs/sha256/ab/cd/<digest>.<key id>` opens the same way; its name without the key id is the SHA-256 digest of its content.

### Keys of the former format

Before 0.4.0, backups were encrypted with `TRAMEO_BACKUP_KEY` (secret key), or `TRAMEO_BACKUP_PUBLIC_KEY` and `TRAMEO_BACKUP_PRIVATE_KEY`. These keys are deprecated:

- set `TRAMEO_BACKUP_RECIPIENTS`, and keep the former keys: new backups are encrypted with age, and the former keys only read back the older backups, until the retention removes them. Then remove them from `.env`;
- alone, the former keys still encrypt new backups, with a warning in the worker's log, until 0.7.0. Backups in the former format can be read back until 1.0.0.

## 6. Restoring

A restore _replaces the whole database_ of the instance with the backup's, and copies back the missing attached files. Everything written after the backup is lost.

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

   An encrypted backup needs the identity, given for this command only:

   ```bash
   docker compose run --rm --no-deps -e TRAMEO_BACKUP_IDENTITY worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   `-e TRAMEO_BACKUP_IDENTITY` takes the variable from the terminal (for example `read -rs TRAMEO_BACKUP_IDENTITY && export TRAMEO_BACKUP_IDENTITY` first): it is not written in `.env`. A backup in the former format needs `TRAMEO_BACKUP_PRIVATE_KEY` the same way, or `TRAMEO_BACKUP_KEY` in `.env`.

4. Start again. The API migrates the database if the backup comes from an older version of Trameo:

   ```bash
   docker compose up -d
   ```

When the instance encrypts its backups, a backup in clear is refused unless you add `--allow-clear`. When it signs them, a backup it did not sign is refused unless you add `--allow-unsigned` (section 5).

Before restoring, the command checks the digest of the dump and of every attached file; this takes a while when there are many. If a file is missing or damaged, it stops without touching anything, neither the instance nor the backup:

- look for these files in another copy of the backups, and put them back in `blobs/`; the log gives their digests, which are also their names;
- otherwise, add `--skip-faulty-files`: everything else is restored, and these files stay missing from the pages.

### What devices see after a restore

Each restore gives the instance a new _generation_. Devices keep a local copy of their pages; at their next connection, they see that this copy belongs to an earlier generation and _do not send it back_ to the server:

- if they hold nothing the backup lacks, they erase their local copy and load the restored state, without asking;
- otherwise, an "The instance was restored" window lists the pages changed since the backup (and the files that had not been sent). "Download (Markdown)" saves the local version of these pages in a file; "Continue" erases the local copy and loads the restored state.

Nothing is merged automatically: the restored state wins. A tab left open, an older version of the app or a device offline during the restore cannot bring the former state back: the server refuses its connection until it is reloaded. Accounts stay signed in, except those whose session was opened after the backup.

### On a new machine

1. Install Trameo as usual (`.env` with the _same_ `POSTGRES_PASSWORD` or a new one, it does not matter), without starting it. Set the same `TRAMEO_SECRETS_KEY` as on the former server: without it, the keys of the AI providers and the settings of the notification channels and of the automations must be entered again. For encrypted backups, set the same `TRAMEO_BACKUP_RECIPIENTS` again, and give the identity to the restore (section 6, step 3). For signed backups, set the same `TRAMEO_BACKUP_SIGNING_KEY` again.
2. Create the volumes, without starting anything:

   ```bash
   docker compose create
   ```

   Then copy the backups back into the `backups` volume (for example with `restic restore` or `rsync` into the path given by `docker volume inspect`), and the copy of the `modules` volume into the volume of the same name.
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

A module that shows **Not loaded: its package is missing** in **Administration** › **Modules** was not copied back: copy the `modules` volume, then restart the API and the worker (`docker compose restart api worker`).

### Restore drill

The automatic proof restores each backup, but not on a new machine. At least once a year, run the full drill on a test machine, with the copy _off the machine_: it is the only way to know that this copy is complete.

## 7. Common problems

| Message                                        | Cause and solution                                                                                                                                                  |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pg_dump failed: … server version mismatch`    | PostgreSQL client and server of different major versions; keep `pgvector/pgvector:1.0.0-pg19-trixie` (PostgreSQL 19) with this image                                |
| `permission denied to create database`         | the PostgreSQL account cannot create the throwaway database: give it `CREATEDB`                                                                                     |
| `… attached file(s) missing from the instance` | the `files` volume lost files: restore them from an earlier backup                                                                                                  |
| `attached files: … damaged` (proof)            | the backups disk damaged a file: it is removed if the instance still has it, and the next backup copies it again (run **Back up now**); check the state of the disk |
| `a backup is already running`                  | wait for the end; a lock older than 6 hours is ignored (worker stopped during a backup)                                                                             |
| `sealed with the key … this instance …`        | the backup was encrypted for other recipients or with a former key: set them again to read it back                                                                  |
| `… is needed: TRAMEO_BACKUP_IDENTITY …`        | encrypted backup: give `TRAMEO_BACKUP_IDENTITY` (or `TRAMEO_BACKUP_PRIVATE_KEY` for the former format) to the restore command                                       |
| `… signed …`, with `--allow-unsigned`          | the backup was not signed with the key of this instance: set the right `TRAMEO_BACKUP_SIGNING_KEY`, or see section 5                                                |
| `TRAMEO_BACKUP_RECIPIENTS: only post-quantum…` | a classic age recipient (`age1…`): create a post-quantum key with `trameo backup keys`                                                                              |
| **Backup late**                                | the worker is not running, or the backups fail: `docker compose ps`, then `docker compose logs worker`                                                              |
