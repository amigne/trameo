# Installing and updating a server

This page is for the person who runs a Trameo server. The server needs only [Docker](https://docs.docker.com/engine/install/) with Compose: the database and the web server come with Trameo.

## Installing

1. In an empty folder, download the two files of the latest version:

   ```bash
   curl -fsSLO https://raw.githubusercontent.com/amigne/trameo/master/docker-compose.yml
   ```

   ```bash
   curl -fsSL -o .env https://raw.githubusercontent.com/amigne/trameo/master/.env.example
   ```

2. Open `.env` and fill in `POSTGRES_PASSWORD`, the password of the database. It has no default, and nothing starts while it is empty. Choose a long random one, with letters and digits only: characters such as `/`, `@` or `#` prevent Trameo from starting. For example:

   ```bash
   openssl rand -hex 24
   ```

3. Check `TRAMEO_VERSION`, the version of Trameo that will run.
4. Download the images, then start Trameo:

   ```bash
   docker compose pull
   ```

   ```bash
   docker compose up -d
   ```

On the machine itself, Trameo answers at `http://localhost/`. To open it from other devices, set up [HTTPS](#https) first.

The other settings are explained in `.env` itself: size of the uploads, storage quota, language and time zone, mail server… After changing one, run `docker compose up -d` again.

## Creating the first account

A new server has no account. It writes a setup code in its log:

```bash
docker compose logs api | grep -i "setup code"
```

Open Trameo in a browser, enter this code and create your account: it is the administrator of the server. The accounts of other people are created from [invitation links](administration.md#inviting-someone).

## HTTPS

With a domain name that leads to your server, and ports 80 and 443 reachable from the Internet, Trameo obtains and renews its certificate by itself. Put the name in `.env`, then run `docker compose up -d`:

```bash
TRAMEO_SITE_ADDRESS=notes.example.org
```

Without HTTPS, nobody can sign in from another device. If you deliberately serve Trameo without it, on a private network, set `TRAMEO_SECURE_COOKIES=false`.

### Behind another reverse proxy

If Traefik, nginx or another proxy already handles HTTPS:

1. Leave `TRAMEO_SITE_ADDRESS=:80`.
2. Point the proxy to the `caddy` service, port 80. `TRAMEO_HTTP_PORT` and `TRAMEO_HTTPS_PORT` change the ports used on the machine.
3. Give the address or the network of the proxy in `TRAMEO_TRUSTED_PROXIES`, for example `172.16.0.0/12`. Without it, everyone shares the same limit of sign-in attempts.
4. Run `docker compose up -d`.

To check, sign in, then look at the log. It must not contain “Request received over plain HTTP in prod”:

```bash
docker compose logs api
```

### Public address

Set `TRAMEO_PUBLIC_URL` to the address at which people open Trameo, for example `https://notes.example.org`. The links in notification e-mails and the [connected applications](administration.md#connected-applications) use it.

## Optional services

- _PDF made by the server_: `docker compose --profile pdf up -d` also starts the rendering service, which needs about 1 GB of memory while it prints. Then choose **Made by the server** in the [PDF export](administration.md#pdf-export) tab.
- _AI assistant and notification channels_: they need `TRAMEO_SECRETS_KEY`, the key that encrypts the secrets stored by Trameo. Create it with the command below, put it in `.env`, and keep a copy of it away from the server.

  ```bash
  docker compose run --rm api trameo generate-secrets-key
  ```

## Updating

1. Read the [notes of the new version](https://github.com/amigne/trameo/releases), and those of the versions in between. They say when something has to be changed.
2. Make a backup:

   ```bash
   docker compose exec worker trameo backup run
   ```

3. Change `TRAMEO_VERSION` in `.env`. If the notes say that `docker-compose.yml` changed, download it again.
4. Download the images, then restart:

   ```bash
   docker compose pull
   ```

   ```bash
   docker compose up -d
   ```

The database is updated when the server starts. Always run `pull` before `up`. To return to the former version, put it back in `TRAMEO_VERSION`, run `docker compose pull`, then [restore the backup](backup.md#6-restoring) made before the update.

## Resetting a forgotten password

An administrator can [reset the password of any other account](administration.md#accounts). For the administrator's own password, use the command line of the server:

```bash
docker compose exec api trameo reset-password <e-mail address>
```

## Turning old web links into page links

A link to a page of Trameo follows this page when it is renamed. In pages written with Trameo 0.4.0 or earlier, especially by AI tools and scripts, some of these links are ordinary web links: they open the page, but do not follow it. A command turns them into page links.

1. List what would change. Nothing is written:

   ```bash
   docker compose exec worker trameo rewrite-page-links
   ```

   The command gives the number of links of each page, and of each synced block. It also lists the addresses written as plain text: it never changes them, but you can replace them by hand.

2. Open Trameo on every device that may hold changes made without a network, until they are sent. A text typed offline next to one of these links, and sent after the command, could be lost or moved.

3. [Make a backup](backup.md), then stop the API and the worker:

   ```bash
   docker compose exec worker trameo backup run
   docker compose stop api worker caddy
   ```

4. Rewrite the links, then start again:

   ```bash
   docker compose run --rm --no-deps worker trameo rewrite-page-links --yes
   docker compose up -d
   ```

When the text of a link is the title of the page, the link shows the new title after a renaming. Any other text is kept as it is. Links that start with the address of the server are recognized when `TRAMEO_PUBLIC_URL` is set in `.env`.

Some links are left as they are, and counted: those in bold or with another formatting, those in a commented passage, and those to a page that is not in the same workspace.

## Running a version that is not published

To run a branch or a commit, build the images from a copy of the repository. `TRAMEO_BUILD_COMMIT` makes the “About” window show the commit:

```bash
TRAMEO_BUILD_COMMIT=$(git rev-parse HEAD) docker compose up -d --build
```
