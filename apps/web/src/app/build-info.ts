/** What identifies this build of the frontend (#151), fixed by vite.config.ts. */

import { currentFormats, dateTimeFormat } from "@trameo/i18n";

export interface BuildInfo {
  /** Commit the frontend was built from (12 characters), empty when unknown. */
  commit: string;
  /** Built from a release tag. */
  release: boolean;
  /** ISO date of the build. */
  date: string;
}

declare const __TRAMEO_BUILD__: BuildInfo | undefined;

export const build: BuildInfo =
  typeof __TRAMEO_BUILD__ === "undefined"
    ? { commit: "", release: false, date: "" }
    : __TRAMEO_BUILD__;

/**
 * What tells this build apart: a release shows its build date, another build its
 * commit. Without a known commit, the build date is the best there is.
 */
export function buildDetail(info: BuildInfo): { kind: "date" | "commit"; value: string } | null {
  if (!info.release && info.commit) return { kind: "commit", value: info.commit.slice(0, 7) };
  if (!info.date) return null;
  return {
    kind: "date",
    value: dateTimeFormat(currentFormats(), { dateStyle: "long" }).format(new Date(info.date)),
  };
}
