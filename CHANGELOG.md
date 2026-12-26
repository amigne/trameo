# Changelog

The notable changes of each version, from the newest to the oldest. The full notes, with the steps to update, are in [docs/releases/](docs/releases/) and on the [releases page](https://github.com/amigne/trameo/releases).

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.4.3] - 2026-12-26

A security release, with no new feature. [Notes](docs/releases/v0.4.3.md)

### Changed

- The database records which automation a button may run, and who chose it. A copy of a button asks before it runs.
- `docker-compose.yml`: the containers run with fewer privileges. Download the file again when updating.
- When an instance encrypts its backups, `verify` and `restore` refuse a backup in clear unless `--allow-clear` is given.
- The automations of a disabled account are suspended.
- An access token limited to some workspaces can no longer change the notification settings or the personal AI keys of the account.
- An import runs for at most 12 hours, and a workspace holds at most 500 automations.

### Fixed

- A click on a button no longer runs its automation twice when the network drops (#894).
- A change in the middle of an emoji no longer leaves a document that cannot be loaded again (#881).
- An edit made while its page moves to another workspace, or while a backup runs, is kept.
- A very large number no longer stops the imports, nor the reading and the export of a database.
- A backup interrupted before its end no longer leaves files behind.

### Security

- Accounts: sessions, access tokens and OAuth codes end together when the password changes or the account is disabled. Signing out without a network ends the session once the network is back.
- AI: a conversation or an automation that used a local model stays with local models, and keys only reach the networks the administrator allows.
- An AI answer counts in the quota even when it is interrupted.
- Moves of pages, imports, exports, uploads, cover images and automations have stricter limits on time, memory and disk space.
- Secret addresses are no longer written to the logs.

## [0.4.2] - 2026-12-25

A consolidation release, with no new feature. [Notes](docs/releases/v0.4.2.md)

### Added

- A [security policy](SECURITY.md) says how to report a vulnerability in private (#820).

### Changed

- The jobs finished in the background are removed from the database after 7 days: they weighed on every backup (#805).
- The Debian base image of the server is updated (#828).
- PostgreSQL uses pgvector 1.0. An existing database keeps working, with no manual step (#830).
- The PDF service uses Gotenberg 9. If an instance uses this service, download `docker-compose.yml` again when updating (#830).
- When several columns of a database have the same name, the server reads the first one, as the application does: values read through the API or exported can change.
- A rollup that lists values shows at most 10,000 characters.
- Zip files compressed with bzip2 or LZMA are refused at import, and so is the merge of two very long pages.
- The administration guides, installation included, are in the user documentation, in English and in French (#826).

### Fixed

- Changes made offline are no longer erased when the session has ended: they are sent at the next sign-in with the same account (#860).
- The title typed while a new page opens no longer ends up in the content of the page (#814).
- The password suggested for the database no longer contains characters that prevent the server from starting (#855).
- An image is offered as a cover or an icon as soon as a page uses it (#848).
- **Administration › Connected applications** warns when no application can connect because `TRAMEO_PUBLIC_URL` is not set; the guide and the notes of 0.4.1 explain this requirement (#815).
- A note whose properties cannot be read no longer stops an import.

### Security

- Imports, documents, comments, templates, automations and the replies of outside services have limits on the time and memory they take.
- Changes received from a device and notification channels are checked more strictly.

## [0.4.1] - 2026-12-24

A consolidation release, with no new feature. [Notes](docs/releases/v0.4.1.md)

- Improved: links to Trameo pages, the About window of the applications, the database picker with the keyboard.
- Security: stricter OAuth connections and registrations, limits on heavy requests, backup keys given to the worker only.
- `TRAMEO_PUBLIC_URL` is now required for the applications connected through OAuth.

## [0.4.0] - 2026-12-22

[Notes](docs/releases/v0.4.0.md)

- Added: MCP connectors with OAuth, AI guidelines, AI access per folder or page, AI usage in money.
- Added: charts, lists of pages, Mermaid diagrams, a gallery of covers.
- Added: home page of a workspace, assisted cleanup, managers of automations.
- Security: backups encrypted with age and post-quantum keys, device token of the Android app kept in the Keystore.

## [0.3.6] - 2026-12-22

A security release. [Notes](docs/releases/v0.3.6.md)

- Security: the web application is served without source maps.

## [0.3.5] - 2026-12-21

A consolidation release, with no new feature. [Notes](docs/releases/v0.3.5.md)

- Security: page history, automations, comments, outgoing calls, imports and access tokens checked more strictly.
- Fixed: content of the trash left out of search and reminders, edits of the server never lost, reconnection, errors limited to the block concerned.

## [0.3.1] - 2026-12-20

A security release. [Notes](docs/releases/v0.3.1.md)

- Security: size of requests limited, arguments of the MCP tools checked, key of the Android application used for published releases only.

## [0.3.0] - 2026-12-20

[Notes](docs/releases/v0.3.0.md)

- Added: reverse relations, rollups, views of a database block, management of row templates.
- Added: linked pages, graph of a workspace, scratchpad, move or copy to another workspace.
- Security: pages of another workspace can no longer be reached through a forged page tree.

## [0.2.1] - 2026-12-16

A polish release. [Notes](docs/releases/v0.2.1.md)

- Improved: pasting Markdown, options of a select, order of properties, reload after a change of modules.
- Fixed: content of the Android application under the system bars.
- Security: pasting a very long line no longer freezes the page.

## [0.2.0] - 2026-12-14

[Notes](docs/releases/v0.2.0.md)

- Added: automations and buttons, notifications and their channels, review dates, relations.
- Added: extension modules installed from the interface, public API, MCP server.
- Security: encrypted backups.

## [0.1.3] - 2026-12-12

[Notes](docs/releases/v0.1.3.md)

- Fixed: signing in and sending files in the Android application.

## [0.1.2] - 2026-12-12

[Notes](docs/releases/v0.1.2.md)

- Added: Windows and Android applications, API tokens, formula columns, presence, PDF made by the server, image icons.
- Security: a new password revokes the API tokens, storage quotas, images pinned by digest, no default database password.

## [0.1.1] - 2026-12-09

[Notes](docs/releases/v0.1.1.md)

- Added: page history, activity in the journal, tabs, locked pages, workspace archives.
- Security: sessions limited to 90 days, limits on sign-in attempts, external covers relayed by the server.

## [0.1.0] - 2026-12-07

The first release. [Notes](docs/releases/v0.1.0.md)

- Block editor, nested pages, folders, tags, properties, templates, databases, search, comments, AI assistant.
- Workspaces with members and roles, imports and exports, offline work, administration, proven backups.

[Unreleased]: https://github.com/amigne/trameo/compare/v0.4.2...dev
[0.4.2]: https://github.com/amigne/trameo/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/amigne/trameo/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/amigne/trameo/compare/v0.3.6...v0.4.0
[0.3.6]: https://github.com/amigne/trameo/compare/v0.3.5...v0.3.6
[0.3.5]: https://github.com/amigne/trameo/compare/v0.3.1...v0.3.5
[0.3.1]: https://github.com/amigne/trameo/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/amigne/trameo/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/amigne/trameo/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/amigne/trameo/compare/v0.1.3...v0.2.0
[0.1.3]: https://github.com/amigne/trameo/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/amigne/trameo/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/amigne/trameo/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/amigne/trameo/releases/tag/v0.1.0
