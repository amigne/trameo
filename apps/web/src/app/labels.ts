import { t } from "./i18n.ts";
/** Name shown for an item whose title may be empty. */
export function pageLabel(title: string): string {
  return title.trim() || t("Untitled");
}

export const kindLabel: Record<string, string> = {
  get page() {
    return t("Page");
  },
  get folder() {
    return t("Folder");
  },
  get database() {
    return t("Database");
  },
};

export function itemKindLabel(kind: string): string {
  // The kind comes from the synced tree: only the table's own keys (#541).
  return Object.hasOwn(kindLabel, kind) ? (kindLabel[kind] as string) : t("Unsupported item");
}

// Names of the proof's checks, as the server writes them (ADR 0012).
const BACKUP_CHECKS: Record<string, () => string> = {
  manifest: () => t("manifest"),
  dump: () => t("dump"),
  "attached files": () => t("attached files"),
  restore: () => t("restore"),
  // Written by proofs made before 0.3.5 when the restore failed (#556).
  restauration: () => t("restore"),
  schema: () => t("schema"),
  counts: () => t("counts"),
  documents: () => t("documents"),
  key: () => t("key"),
  sealing: () => t("sealing"),
};

export function isKnownBackupCheck(name: string): boolean {
  return Object.hasOwn(BACKUP_CHECKS, name);
}

/** A check of a backup proof, in the interface language; an unknown one as written. */
export function backupCheckLabel(name: string): string {
  const label = Object.hasOwn(BACKUP_CHECKS, name) ? BACKUP_CHECKS[name] : undefined;
  return label ? label() : name;
}
