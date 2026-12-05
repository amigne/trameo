/** Messages of the shared components (ADR 0027). */
import { addMessages, useT } from "@trameo/i18n";
import en from "../locales/en.json" with { type: "json" };
import fr from "../locales/fr.json" with { type: "json" };

export const NAMESPACE = "ui";

addMessages(NAMESPACE, { en, fr });

export function useUiT() {
  return useT(NAMESPACE);
}
