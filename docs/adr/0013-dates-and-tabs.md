# ADR 0013 — Dates in text and tabs

- **Status**: accepted
- **Date**: 2026-12-01

## Context

The Notion import flattened two common elements (ADR 0011):

- **date mentions** (`@3 septembre 2026`, ranges, reminders), turned into fixed text;
- **tabs**, turned into collapsible blocks: the content stayed, the presentation was lost.

These two elements are also useful without import ([amigne/trameo#6](https://github.com/amigne/trameo/issues/6), [amigne/trameo#7](https://github.com/amigne/trameo/issues/7)). For dates, each person must see them **in the format they chose**: two readers of the same page see the same date, each in their own way.

## Decision

### Dates

- **Inline `date` node**, with two attributes:
  - `start`: the date;
  - `end`: the end of a range, optional.
- **Two value forms**:

  | Form         | Example             | Meaning                                                           |
  | ------------ | ------------------- | ----------------------------------------------------------------- |
  | day          | `2026-09-03`        | a calendar day, the same everywhere, without time zone            |
  | day and time | `2026-09-03T12:30Z` | an instant in UTC, to the minute, shown in the reader's time zone |

  An end has the same form as the start. An unreadable value stays in the page; it is shown struck through ("Invalid date").

- **Input**:
  - "@" offers dates along with members: "Today", "Tomorrow", "Yesterday", "Now", or the typed date (`3/9`, `3/9/2026`, `2026-09-03`, `3 sept`, `1er décembre 2026`). Without a year, it is the next occurrence;
  - "/date" inserts today's date and opens the edit panel.
- **Panel** (click on a date): the browser's native date fields, "Time" and "End date" checkboxes, "Today" and "Delete" buttons. Native fields are accessible and follow the system language, without a calendar library.
- **Reader preferences**, stored in the account (`users.preferences`, JSON, migration 0008), so that they follow the person on all their devices:
  - `date_format`: "3 sept. 2026" (`medium`, default), "03/09/2026" (`numeric`), "2026-09-03" (`iso`), "jeudi 3 septembre 2026" (`long`);
  - `relative_dates`: "today", "tomorrow", "in 3 days" for dates less than a week away.

  They are set in **My account › Display**, and apply immediately to open pages. The editor receives them through a `DateHost`, like the `PeopleHost` for mentions (ADR 0011). Task due dates follow the same format.

- **Markdown and plain text**: the neutral value, `2026-09-03`, `2026-09-03 12:30 UTC`, `2026-12-21 → 2027-01-04`. The file thus does not depend on the person who exports, and it reads back without ambiguity. Search will index this same text.
- **Notion import**: `mention.date` becomes a date. A time with an offset (`+02:00`) or with a separate time zone (`time_zone`) is converted to UTC. A reminder is a date like any other: the reminder itself is not carried over. "@Today" in a template becomes the import date.

### Tabs

| Block | Node   | Content              | Attributes                                   |
| ----- | ------ | -------------------- | -------------------------------------------- |
| Tabs  | `tabs` | `tab+`               | —                                            |
| Panel | `tab`  | `block+` (isolating) | `title` (otherwise "Tab n"), optional `icon` |

- **The open tab is not stored** (same principle as the collapsible block, ADR 0009): everyone sees the page their own way, and a reader can switch tabs. The first one opens by default. When the cursor enters a hidden panel (from the keyboard, for example), that panel opens.
- **Accessibility**: ARIA pattern `tablist` / `tab` / `tabpanel`. Arrows, Home and End to switch tabs, Enter to write in the panel, F2 or double-click to rename.
- **"Tabs" toolbar** (`contextToolbar`): add a tab after the one under the cursor, move it left or right, remove the tabs (each panel becomes a level 3 heading followed by its content), delete the tab. The "+" button of the tab bar adds a panel at the end. At most 20 panels.
- **Hidden panels** through a dedicated attribute (`data-inactive`), hidden on screen only: the printable version shows all panels, each with its title.
- **Markdown**: one `<details>` per panel, the first one open. Title and content stay grouped, and Trameo's import reads them back as collapsible blocks.
- **Plain text**: the title of each panel, then its content.
- **Notion import**: the `tab` block becomes tabs. Each child is a paragraph: its text is the panel title, its icon the panel's icon, its children the content. Beyond 20 panels, the extra ones join the last one, each under a heading.

## Consequences

- A device still on an older version shows these new nodes as "not supported here", without losing them (ADR 0005).
- `PATCH /me` accepts `name` and `preferences`, each optional. `UserOut` returns the preferences; an account cached by an older version takes the default values.
- The date format is in French (`fr-FR`), like the rest of the interface. Formats will come with the translation of the interface.

## Rejected options

- **Date format chosen by the author, stored in the node**: the page would impose itself on all its readers.
- **Free format** (`%d/%m`): four formats cover common use, with no risk of an unreadable format.
- **Instant with the author's time zone** (`+02:00`): two different values for the same instant. UTC leaves only one value, and the display follows the reader.
- **Preferences in the browser**: they would not follow the person from one device to another.
- **Calendar library**: native fields are enough, with no extra weight.
- **Open tab stored in the page**: it would change for everyone on every click, and a reader could not switch tabs.
- **Tabs as headings in the Markdown export**: the heading level depends on the context, and the panels would blend into the rest of the page.
