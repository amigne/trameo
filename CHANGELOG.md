# Changelog

The notable changes of each version, from the newest to the oldest. The full notes, with the steps to update, are in [docs/releases/](docs/releases/) and on the [releases page](https://github.com/amigne/trameo/releases).

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.6.0] - 2026-12-31

Translation of pages, HTML export, CSV import and a diagram wizard. [Notes](docs/releases/v0.6.0.md)

### Added

- Read a page in another language with AI, without changing it (#1017).
- Export of pages, folders, databases and workspaces as HTML (#101).
- Import of a CSV file into a new or existing database (#100).
- Diagram wizard for Mermaid blocks (#503).
- Filters on the rows a relation offers (#1011), and choice of the rows of a database offered in links (#1010).
- Default width of the new pages, by workspace, and for the journal, the scratchpad and the reading list (#1039).
- Order of the properties of one page (#396).

### Changed

- Arrows replace the scrollbar of the tab bar (#1018).
- The links written in synced blocks are counted (#446), and views filter and sort by rollups (#1106).
- Dates reached wait for the rate of the automations instead of being refused (#906).
- The refusal of the former backup keys is postponed to 0.7.0 (#1175).
- `docker-compose.yml`: Gotenberg 9.17 (#1073). Download the file again when updating.

### Fixed

- Trameo archives carry the comments (#1237). Export again a workspace moved with an earlier version.
- Values past the most choices are counted as lost before a change of type (#1169).
- A text being typed is saved when its page goes away (#1154), as are the settings of the AI (#1205).
- A version is restored while a translation is shown (#1152).
- A comment not sent is kept when its discussion closes (#1221).
- Times are typed in the time zone of the account (#1206).
- The notifications and the indexing go on after the worker was killed (#1212).
- AI quotas and prices keep their value with a dot between thousands (#1207).
- `createPage` leaves no page behind when a property is refused (#1155).
- Bold and code on the same text (#1001), very long tables (#1004), and addresses pasted into code (#966).
- A shared file stays readable when its page moves inside the workspace (#1070).
- Windows and lists after a network failure (#964, #987, #989).
- Files opened in a new tab (#902) and phone links (#903) in the Windows and Android apps.
- Long texts, code and cards in the browser add-on (#972, #973, #974).
- Backups: names of missing backups and files (#907, #1005), and alerts with a malformed webhook address (#985).
- Imports leave out what they cannot read (#922, #984), and report what is past the limits (#1220, #1239).
- A Notion import of more than an hour keeps its files (#1238).
- The header of imported notes is read as YAML 1.2 (#1219), and Markdown exports quote the texts that read as numbers (#1240).
- Invalid texts, numbers and dates are refused with a clear answer (#872, #901).

### Security

- Four weaknesses, two of medium severity and two of low severity, described in the security advisories of this release.
- `js-yaml`, `ws` and `glob` are raised to their fixed versions (#1072).

## [0.5.1] - 2026-12-30

Fixes for changes that could be lost, touch screens and the dark theme. [Notes](docs/releases/v0.5.1.md)

### Changed

- The formatting bar is at the bottom of the screen on touch devices (#1042).
- Selected text has the colors of Trameo (#1044), and highlights are brighter in the dark theme (#1045).
- Removing an option used by pages asks first (#917), as does replacing an automation changed by someone else (#920).

### Fixed

- Changes made offline keep their "not sent" mark until they are sent (#988).
- Text added to an empty page being deleted is kept (#919), and a moved row keeps its latest values (#918).
- A file that cannot be sent no longer holds back the others (#904), and the list of files of a page stays the most recent (#896).
- Rows in the trash keep their values when their database moves (#898).
- After a restore, the apps no longer reload in a loop (#1000), and the check of the local copies is safe with several tabs (#1048, #1049).
- **Open** is under the pointer at the end of a row (#1012).
- Escape cancels a change of value (#912), and a click in a number keeps its decimals (#913).
- A text changed to a number reads thousands separators (#986); to a date, it counts dates that do not exist as lost (#967).
- A card dropped on a board by person keeps its other people (#915).
- A module stays limited when its last workspace is unticked (#916).
- The guide says what a restore on a new machine needs besides the backup (#905).

### Security

- Two weaknesses of low severity, described in the security advisories of this release.
- `minimatch` and `zbus` are raised to their fixed versions (#1015).

## [0.5.0] - 2026-12-28

A reading list for web pages, a browser add-on that fills it, and signed backups. [Notes](docs/releases/v0.5.0.md)

### Added

- Reading list: keep the address or the whole text of a web page, to read it later, even offline (#889).
- Browser add-on for Firefox, Firefox for Android, Chrome, Edge and Brave, which saves the page shown (#890, #891).
- Right-click menus on the links to pages and in the sidebar (#783).
- Signature of the backups, with `TRAMEO_BACKUP_SIGNING_KEY`.
- `trameo rewrite-page-links` turns the old web links to pages into page links (#806).
- `trameo backup restore --skip-faulty-files` restores a backup without its damaged files (#959).
- Links open with the keyboard (#866).
- A page of the guide to connect Claude, ChatGPT and other AI tools (#760).

### Changed

- `docker-compose.yml`: each service only reaches the ones it needs. Download the file again when updating.
- A restore reads every attached file before it changes anything (#959).
- An application that asks to connect and is not authorized is forgotten after a day (#863).

### Fixed

- Changes made to the same list, table, columns or word on two devices no longer lock the page (#982, #996).
- A page is merged once, with what is written meanwhile (#882), and a change that could not be stored is not lost (#861).
- A page stays usable when one of its database views cannot be drawn (#885), and a chart leaves out a row whose date does not exist (#864).
- Button steps and charts can be created over plain HTTP (#868).
- An automation started by a new page finds this page (#958).
- The window of unsent changes opens on Windows and Android after a restore of the server (#960).
- The history of a run says when a result was not kept whole (#884).
- A discussion can be resolved past the limit of comments of a page (#883).

### Security

- A backup replaced or changed by someone else is refused when the instance signs its backups.
- A page restricted to local AI models stays with them, also through automations.
- The PDF service no longer reaches the database, nor the outside.
- Imports, cover images and comments have stricter limits on memory and disk space.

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

[Unreleased]: https://github.com/amigne/trameo/compare/v0.6.0...dev
[0.6.0]: https://github.com/amigne/trameo/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/amigne/trameo/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/amigne/trameo/compare/v0.4.3...v0.5.0
[0.4.3]: https://github.com/amigne/trameo/compare/v0.4.2...v0.4.3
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
