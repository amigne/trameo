# ADR 0027 — Internationalization

- **Status**: accepted
- **Date**: 2026-12-04
- For [amigne/trameo#13](https://github.com/amigne/trameo/issues/13), with [amigne/trameo#14](https://github.com/amigne/trameo/issues/14) (development language). Extends the display preferences of issue #6 and the module contract of [ADR 0005](0005-modules-de-blocs.md).

## Context

Every user-facing text is hardcoded in French: the web app, the editor and its block modules, server errors and server-made text (CSV headers, « Sans titre » in exports, alert e-mails). Dates and numbers are formatted with a fixed `fr-FR`. Trameo should offer several interface languages, and each person should choose how dates, times and numbers look, independently of the language (#13). The development language is English (#14).

## Decision

### Library: i18next

- **i18next** with **react-i18next**, catalogs extracted by **i18next-cli**.
- **Keys are the English source text** (`t("New page")`), with `keySeparator` and `nsSeparator` off. The code reads in English and needs no key naming; a missing translation shows the English text.
- Interpolation `{{name}}`; plurals with i18next's suffixes (`_one`, `_other`…, from `Intl.PluralRules`). For plural keys the English catalog is written too (the key alone is not a plural).
- Lingui was the other candidate. Its macros need a compile step (Babel or SWC) that Vite 8 with plugin-react 6 no longer runs, and modules installed at run time (phase 3) must register their messages at run time anyway.

### Catalogs and namespaces

- Each package has its catalogs in `locales/<language>.json` and its namespace: `app` (web), `editor`, `workspace`, and one per block module, named by the module id. `@trameo/i18n` holds the instance, the formatting helpers and the list of locales.
- French is the first translation; English is the source. A language falls back to English.
- CI runs the extraction in check mode: a string added to the code without its catalog entry, or a catalog entry no code uses, fails the build. A French entry left empty fails too. An English `_one` value identical to its `_other` value fails as well ("1 pages"), unless its key is listed in `SAME_SINGULAR` (`scripts/plural-forms.mjs`) as meant to read like the plural.

### Module contract (ADR 0005)

- `TrameoModule.messages?: Record<language, Record<string, string>>`, registered in the module's namespace when the module loads.
- Titles, descriptions, keywords and labels of slash and toolbar items stay English in the definition and are translated when shown. The slash menu searches the English and the translated keywords.
- Slash commands (`command`) stay English and identical in every language.

### Language and formats are preferences

- `users.preferences` gains:
  - `locale`: a regional locale among the offered ones (`en-US`, `en-GB`, `fr-FR`, `fr-CH` to start). The language picks the messages; the region gives the default formats. Absent: the browser's best match, else the instance default.
  - `time_zone`: an IANA zone. Absent: the instance zone.
  - `hour_cycle`: `h23` or `h12`. Absent: the locale's.
  - `number_format`: a separator pair, `1,234.5`, `1.234,5`, `1 234,5` or `1'234.5`. Absent: the locale's.
  - `date_format` and `relative_dates` stay; the four date presets are drawn in the locale.
- The instance sets `TRAMEO_DEFAULT_LOCALE` and `TRAMEO_TIME_ZONE`, given by `GET /api/v1/instance` (also before login).
- Every date, time and number rendering takes these settings as parameters (`FormatSettings`); no code names a locale. Exports stay locale-neutral: ISO dates, `.` decimals.

### Server

- API errors keep `detail` as an English sentence and add a stable `code` with its `params` (`{"detail": "Page not found", "code": "page_not_found"}`). The client translates the code and falls back to `detail`.
- Text the server writes for a person (CSV header, untitled page, member without a name, alert e-mails) uses that person's language, or the instance default for e-mails to the administrator. The server has a small catalog of its own (`trameo.core.i18n`, translations in `trameo.core.locales`), English source, French translation.

### What is not translated

- Content: titles, view names, option names already in a document stay as written. A default name written when something is created (« Untitled », « Table ») is in the creator's language.
- Macros (`{{date}}`, `{{PARENT}}`, ADR 0026) and slash commands: English everywhere.

### Order

1. `@trameo/i18n`, preferences (server and client), the account dialog, formats through `FormatSettings`.
2. The web app's strings.
3. Editor, block modules and workspace defaults, with module messages.
4. Server error codes and server-made text.
5. #14: identifiers, comments and test names still in French.

## Implementation notes

- **Marking and showing.** `msg("…")` marks a text for extraction without translating it (module entries, tables of labels); `t(label)` translates it where it is drawn. `shown(entry, text)` (`@trameo/editor`) translates a slash or toolbar entry in the namespace of the module that declared it.
- **Sorting.** `collator(options)` (`@trameo/i18n`) gives an `Intl.Collator` for the current locale, cached per locale and options. No code builds a collator or calls `localeCompare` with a fixed locale. Aliases and page titles are lowercased with `toLowerCase()`, which does not depend on the locale.
- **Error codes.** `UserError` and its subclasses carry `code` and `params`; `ApiError(status, code, detail)` raises one from a router. The client maps each code to a message in `apps/web/src/app/errors.ts` and falls back to `detail`. A failed import keeps `error_code` and `error_params` (migration `0003_search_and_admin`), so its message follows the reader's language.
- **Language of a request.** `LanguageMiddleware` sets a `ContextVar` from `Accept-Language`, else the instance default; once the session is read, the account's `locale` wins. Background work sets it with `speaking(language)`: an import speaks its author's language, backup alerts the instance's.
- **Server-made names.** The import folder is named `tr("{source} import")` followed by the ISO date, the personal workspace `tr("{name}'s workspace")`, a mention without a name `tr("Person")`.
- **Stable identifiers are English.** Backup check names (`manifest`, `dump`, `attached files`, `restore`, `schema`, `counts`, `documents`) and alert channels (`webhook`, `email`) are stored and sent in English; the client translates them for display.
- **Not changed.** The search configuration keeps its name `trameo_fr`, and exports keep their `fichiers/` folder: renaming them would change existing databases and archives for no gain to the reader.
- **#14 done.** Identifiers, comments, docstrings, logs, CLI text, OpenAPI descriptions and test names are in English. Test data may stay French, as content. The user documentation (`docs/*.md`) and the titles of ADRs 0001 to 0013 are still French.

## Consequences

- Each string of the interface exists twice to maintain (English in code, French in the catalog); CI keeps them aligned.
- A person sees the interface in their language whatever the workspace; two people in one workspace may see different formats for the same date, as with #6.
- The English source texts become part of the module contract: changing one orphans its translations, which CI reports.

## Rejected

- **French source strings with an English catalog**: contrary to the development language (#14), and every new language would translate from French.
- **Named keys** (`page.new`): one more name to invent and look up for each string.
- **Locale-bound formats only**: the person could not, say, read French with ISO dates and 24 h time in a US region.
