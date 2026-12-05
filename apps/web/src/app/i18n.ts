/** Messages of the web app (ADR 0027): English in the code, translations in `locales/`. */
import { addMessages, translator, useT } from "@trameo/i18n";
import en from "../../locales/en.json" with { type: "json" };
import fr from "../../locales/fr.json" with { type: "json" };

export const NAMESPACE = "app";

addMessages(NAMESPACE, { en, fr });

/** For code outside components (the language is the current one at the call). */
export const t = translator(NAMESPACE);

/** In a component: re-renders when the language or the formats change. */
export function useAppT() {
  return useT(NAMESPACE);
}
