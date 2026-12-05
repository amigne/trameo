/** Messages of the editor (ADR 0027): English in the code, translations in `locales/`. */
import { addMessages, translator, useT } from "@trameo/i18n";
import en from "../locales/en.json" with { type: "json" };
import fr from "../locales/fr.json" with { type: "json" };

export const NAMESPACE = "editor";

addMessages(NAMESPACE, { en, fr });

export const t = translator(NAMESPACE);

export function useEditorT() {
  return useT(NAMESPACE);
}
