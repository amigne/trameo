/**
 * What identifies this build (#151). The server gives it to signed-in accounts only
 * (#236): nothing in the public bundle tells the version.
 */

import { currentFormats, dateTimeFormat } from "@trameo/i18n";

export interface BuildInfo {
  /** Commit the server was built from (12 characters), empty when unknown. */
  commit: string;
  /** Built from a release tag. */
  release: boolean;
  /** ISO date of the build. */
  date: string;
}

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
