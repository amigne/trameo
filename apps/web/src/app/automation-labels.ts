/**
 * Labels of the automation catalog in the reader's language (#251). The server sends
 * English labels; Trameo's own entries are translated here, those of modules (#226) are
 * shown as their module gives them.
 */
import { t } from "./i18n.ts";

interface EntryText {
  label: () => string;
  description?: () => string;
}

const ENTRIES: Record<string, EntryText> = {
  "core.manual": {
    label: () => t("Run manually"),
    description: () => t("Started by a person, with “Run now”."),
  },
  "core.page_created": {
    label: () => t("Page created"),
    description: () => t("A page is created in the workspace, or in a given folder."),
  },
  "core.property_changed": {
    label: () => t("Property changed"),
    description: () =>
      t("A property of a page or a database row changes, optionally from or to a value."),
  },
  "core.webhook_received": {
    label: () => t("Incoming webhook"),
    description: () =>
      t("Another service calls the automation's secret URL; its body becomes the trigger's data."),
  },
  "core.schedule": {
    label: () => t("Schedule"),
    description: () => t("Every day, week or month at a set time, or following a cron expression."),
  },
  "core.date_reached": {
    label: () => t("Date reached"),
    description: () =>
      t(
        "A date property of a page or a database row reaches a moment: the same day, or some days before or after.",
      ),
  },
  "core.compare": { label: () => t("Compare"), description: () => t("Compares two values.") },
  "core.notify": {
    label: () => t("Send a notification"),
    description: () => t("Notifies members of the workspace, on the channels they chose."),
  },
  "core.create_page": {
    label: () => t("Create a page"),
    description: () =>
      t("Creates a page, from a template if one is chosen, in a folder or at the root."),
  },
  "core.insert_blocks": {
    label: () => t("Insert content"),
    description: () => t("Inserts text (Markdown) or a template into a page."),
  },
  "core.set_properties": {
    label: () => t("Set properties"),
    description: () => t("Sets property values of a page or a database row."),
  },
  "core.check_tasks": {
    label: () => t("Check tasks"),
    description: () => t("Checks or unchecks the tasks of a page, or those under a heading."),
  },
  "core.change_tags": {
    label: () => t("Add or remove tags"),
    description: () => t("Adds tags to a page (created if needed) or removes some."),
  },
  "core.ai_agent": {
    label: () => t("Run an AI agent"),
    description: () =>
      t("Gives a task to the AI, with pages it may read, and writes its answer in a page."),
  },
  "core.webhook": {
    label: () => t("Call a webhook"),
    description: () => t("Sends an HTTP request to an outside service, with a JSON body."),
  },
  "core.move_page": {
    label: () => t("Move a page"),
    description: () => t("Moves a page to a folder or to the root, or puts it in the trash."),
  },
};

/** A value of a label table, for a key of an automation (synced): own keys only (#541). */
function own<T>(table: Record<string, T>, key: string): T | undefined {
  return Object.hasOwn(table, key) ? table[key] : undefined;
}

export function entryLabel(id: string, fallback: string): string {
  return own(ENTRIES, id)?.label() ?? fallback;
}

export function entryDescription(id: string, fallback: string): string {
  return own(ENTRIES, id)?.description?.() ?? fallback;
}

const SETTINGS: Record<string, () => string> = {
  folder: () => t("Folder"),
  subfolders: () => t("Including its subfolders"),
  property: () => t("Property"),
  from: () => t("From"),
  to: () => t("To"),
  left: () => t("Value"),
  operator: () => t("Operator"),
  right: () => t("Compared with"),
  title: () => t("Title"),
  message: () => t("Message"),
  severity: () => t("Severity"),
  page: () => t("Page"),
  template: () => t("Template"),
  position: () => t("Where"),
  heading: () => t("Under the heading"),
  markdown: () => t("Text"),
  values: () => t("Values"),
  checked: () => t("Checked"),
  add: () => t("Add"),
  remove: () => t("Remove"),
  trash: () => t("To the trash"),
  url: () => t("URL"),
  method: () => t("Method"),
  headers: () => t("Headers"),
  body: () => t("Body (JSON)"),
  secret: () => t("Signing secret"),
  check: () => t("Check"),
  every: () => t("Every"),
  time: () => t("Time"),
  weekday: () => t("Day of the week"),
  day: () => t("Day of the month"),
  cron: () => t("Cron expression"),
  time_zone: () => t("Time zone"),
  when: () => t("When"),
  days: () => t("Days"),
  prompt: () => t("Task"),
  sources: () => t("Pages it reads"),
  mode: () => t("Where it writes"),
};

/** Help under some settings of Trameo's own entries. */
export function settingHint(entry: string, name: string): string | undefined {
  if (entry === "core.schedule" || entry === "core.date_reached") {
    if (name === "cron") return t("Five fields: minute, hour, day, month, day of the week.");
    if (name === "time_zone") return t("Your time zone by default.");
    if (name === "time" && entry === "core.date_reached")
      return t("Empty: the time of the date, or 9:00.");
    if (name === "time") return t("Empty: 9:00.");
    return undefined;
  }
  if (entry === "core.webhook_received") {
    if (name === "check")
      return t(
        "Besides the secret URL: a signature made with the secret below, or an API token of a member who can edit.",
      );
    if (name === "secret") return t("For the signature check.");
    return undefined;
  }
  if (entry === "core.ai_agent") {
    if (name === "prompt")
      return t("What the agent does, as you would ask the assistant. Variables may be used.");
    if (name === "sources") return t("With its subpages. Empty: no page.");
    if (name === "page") return t("Empty: the page of the trigger.");
    if (name === "title")
      return t("Variables may be used, such as {{example}}.", { example: "{{date}}" });
    return undefined;
  }
  if (entry !== "core.webhook") return undefined;
  switch (name) {
    case "headers":
      return t("One per line: Name: value.");
    case "body":
      return t("JSON; variables may be used in its values. Empty: a description of the run.");
    case "secret":
      return t("Optional: signs each request, so that the receiver can check it.");
    default:
      return undefined;
  }
}

/** A setting's label: Trameo's own translated; a module's as it gives it. */
export function settingLabel(entry: string, name: string, fallback: string): string {
  if (entry === "core.notify" && name === "to") return t("Recipients");
  if (entry === "core.page_created" && name === "folder") return t("In the folder");
  if (entry === "core.property_changed" && name === "folder") return t("In the folder");
  if (entry === "core.ai_agent" && name === "page") return t("The page");
  if (entry === "core.ai_agent" && name === "folder") return t("Folder of the new page");
  if (entry === "core.ai_agent" && name === "template") return t("Template of the new page");
  if (entry === "core.ai_agent" && name === "title") return t("Title of the new page");
  if (entry.startsWith("core.")) return own(SETTINGS, name)?.() ?? fallback;
  return fallback || name;
}

const CHOICES: Record<string, () => string> = {
  equals: () => t("is"),
  differs: () => t("is not"),
  contains: () => t("contains"),
  empty: () => t("is empty"),
  not_empty: () => t("is not empty"),
  greater: () => t("is greater than"),
  less: () => t("is less than"),
  low: () => t("Low"),
  normal: () => t("Normal"),
  high: () => t("High"),
  urgent: () => t("Urgent"),
  end: () => t("At the end"),
  start: () => t("At the start"),
  heading: () => t("Under a heading"),
  url: () => t("The secret URL only"),
  signature: () => t("A signature of the body"),
  token: () => t("An API token"),
  // `day` is also a setting; as a choice of "Every", it is the day.
  day: () => t("Day"),
  week: () => t("Week"),
  month: () => t("Month"),
  cron: () => t("Cron expression"),
  monday: () => t("Monday"),
  tuesday: () => t("Tuesday"),
  wednesday: () => t("Wednesday"),
  thursday: () => t("Thursday"),
  friday: () => t("Friday"),
  saturday: () => t("Saturday"),
  sunday: () => t("Sunday"),
  on: () => t("On the date"),
  append: () => t("At the end of a page"),
  replace: () => t("In place of a page's content"),
  new_page: () => t("In a new page"),
  before: () => t("Days before"),
  after: () => t("Days after"),
};

export function choiceLabel(entry: string, value: string): string {
  return entry.startsWith("core.") ? (own(CHOICES, value)?.() ?? value) : value;
}

export function automationState(state: string): string {
  switch (state) {
    case "active":
      return t("Active");
    case "paused":
      return t("Paused");
    case "suspended":
      return t("Suspended");
    default:
      return state;
  }
}

/** Why an automation was suspended, or why a run did not start or stopped. */
export function reasonLabel(reason: string): string {
  switch (reason) {
    case "author_left":
      return t("its author can no longer manage the workspace");
    case "device_cursor":
      return t("what the device sent does not match the automation");
    case "device_time":
      return t("the device says it started before the automation's last change");
    case "failures":
      return t("it failed too many times in a row");
    case "rate":
      return t("it was started too often");
    case "module":
      return t("a module it uses was removed, disabled or limited to other workspaces");
    case "paused":
      return t("it is paused");
    case "suspended":
      return t("it is suspended");
    case "held":
      return t("automations are on hold");
    case "depth":
      return t("too many automations started one another");
    case "per_minute":
      return t("too many runs this minute");
    case "per_day":
      return t("too many runs today");
    case "time":
      return t("the run took longer than allowed");
    default:
      return reason;
  }
}

export function runState(state: string): string {
  switch (state) {
    case "queued":
      return t("Queued");
    case "running":
      return t("Running");
    case "waiting":
      return t("Waiting to retry");
    case "succeeded":
      return t("Succeeded");
    case "failed":
      return t("Failed");
    case "refused":
      return t("Not started");
    case "stopped":
      return t("Stopped");
    default:
      return state;
  }
}

/** A variable as people read it in the menu that inserts it. */
export function variableLabel(name: string): string {
  if (name === "date") return t("Today's date");
  if (name === "time") return t("Current time");
  if (name === "error.message") return t("Error message");
  if (name === "error.step") return t("Step that failed");
  return name;
}
