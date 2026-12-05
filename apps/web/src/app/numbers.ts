/** Number properties shown in their format (#17): plain, thousands, percent, currency. */

import {
  currentFormats,
  type FormatSettings,
  formatNumber as formatLocaleNumber,
} from "@trameo/i18n";
import type { NumberFormat } from "@trameo/workspace";
import { t } from "./i18n.ts";

export const NUMBER_FORMAT_LABEL: Record<NumberFormat, string> = {
  get plain() {
    return t("Number");
  },
  get thousands() {
    return t("Number with thousands separator");
  },
  get percent() {
    return t("Percent");
  },
  get EUR() {
    return t("Euro (€)");
  },
  get CHF() {
    return t("Swiss franc (CHF)");
  },
  get USD() {
    return t("US dollar ($)");
  },
  get GBP() {
    return t("Pound sterling (£)");
  },
  get JPY() {
    return t("Yen (¥)");
  },
  get CAD() {
    return t("Canadian dollar");
  },
  get AUD() {
    return t("Australian dollar");
  },
  get CNY() {
    return t("Yuan");
  },
  get INR() {
    return t("Indian rupee");
  },
  get KRW() {
    return t("Won");
  },
  get BRL() {
    return t("Real");
  },
  get RUB() {
    return t("Ruble");
  },
  get TRY() {
    return t("Turkish lira");
  },
  get MXN() {
    return t("Mexican peso");
  },
  get SEK() {
    return t("Swedish krona");
  },
  get NOK() {
    return t("Norwegian krone");
  },
  get DKK() {
    return t("Danish krone");
  },
  PLN: "Złoty",
};

function options(format: NumberFormat): Intl.NumberFormatOptions {
  if (format === "plain") return { maximumFractionDigits: 10, useGrouping: false };
  if (format === "thousands") return { maximumFractionDigits: 10 };
  if (format === "percent") return { style: "percent", maximumFractionDigits: 2 };
  return { style: "currency", currency: format };
}

/** "3500", "3 500", "50 %", "3 500,00 €"… in the reader's locale and separators. */
export function formatNumber(
  value: number,
  format: NumberFormat,
  formats: FormatSettings = currentFormats(),
): string {
  return formatLocaleNumber(value, formats, options(format));
}
