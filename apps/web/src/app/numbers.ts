/** Number properties shown in their format (#17): plain, thousands, percent, currency. */
import type { NumberFormat } from "@trameo/workspace";
import { APP_LOCALE } from "./locale.ts";

export const NUMBER_FORMAT_LABEL: Record<NumberFormat, string> = {
  plain: "Nombre",
  thousands: "Nombre avec séparateur de milliers",
  percent: "Pourcentage",
  EUR: "Euro (€)",
  CHF: "Franc suisse (CHF)",
  USD: "Dollar américain ($)",
  GBP: "Livre sterling (£)",
  JPY: "Yen (¥)",
  CAD: "Dollar canadien",
  AUD: "Dollar australien",
  CNY: "Yuan",
  INR: "Roupie indienne",
  KRW: "Won",
  BRL: "Réal",
  RUB: "Rouble",
  TRY: "Livre turque",
  MXN: "Peso mexicain",
  SEK: "Couronne suédoise",
  NOK: "Couronne norvégienne",
  DKK: "Couronne danoise",
  PLN: "Złoty",
};

const cache = new Map<string, Intl.NumberFormat>();

function formatter(format: NumberFormat, locale: string): Intl.NumberFormat {
  const key = `${locale}|${format}`;
  let found = cache.get(key);
  if (!found) {
    const options: Intl.NumberFormatOptions =
      format === "plain"
        ? { maximumFractionDigits: 10, useGrouping: false }
        : format === "thousands"
          ? { maximumFractionDigits: 10 }
          : format === "percent"
            ? { style: "percent", maximumFractionDigits: 2 }
            : { style: "currency", currency: format };
    found = new Intl.NumberFormat(locale, options);
    cache.set(key, found);
  }
  return found;
}

/** "3500", "3 500", "50 %", "3 500,00 €"… in the interface locale. */
export function formatNumber(value: number, format: NumberFormat, locale = APP_LOCALE): string {
  return formatter(format, locale).format(value);
}
