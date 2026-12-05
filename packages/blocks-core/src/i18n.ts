/**
 * Messages of the core blocks (ADR 0027), in the namespace of the module ("core"):
 * English in the code, translations in `locales/`.
 */
import { addMessages, msg, translator, useT } from "@trameo/i18n";
import en from "../locales/en.json" with { type: "json" };
import fr from "../locales/fr.json" with { type: "json" };

export const NAMESPACE = "core";
export const messages = { en, fr };

addMessages(NAMESPACE, messages);

export const t = translator(NAMESPACE);
export { msg };

export function useCoreT() {
  return useT(NAMESPACE);
}
