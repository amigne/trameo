/**
 * Messages of the workspace model (ADR 0027): default names written when something is
 * created, in the language of the person who creates it.
 */
import { addMessages, translator } from "@trameo/i18n";
import en from "../locales/en.json" with { type: "json" };
import fr from "../locales/fr.json" with { type: "json" };

export const NAMESPACE = "workspace";

addMessages(NAMESPACE, { en, fr });

export const t = translator(NAMESPACE);
