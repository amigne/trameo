/** Who may read a folder, a page or a database with AI (#112): every model, local models
 * only, or none. A subpage can only restrict what its parents allow. */
import {
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
} from "@trameo/ui";
import { AI_ACCESS_LEVELS, type AiAccess, setAiAccess, type TreeSnapshot } from "@trameo/workspace";
import { Sparkles } from "lucide-react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";

export function aiAccessLabel(level: AiAccess): string {
  switch (level) {
    case "off":
      return t("Off");
    case "local":
      return t("Local models only");
    default:
      return t("All models");
  }
}

/** "AI: …" in an actions menu: its own setting, levels its parents forbid disabled. */
export function AiAccessChoice({ doc, tree, id }: { doc: Y.Doc; tree: TreeSnapshot; id: string }) {
  const inherited = AI_ACCESS_LEVELS.indexOf(tree.inheritedAiAccess(id));
  const effective = tree.aiAccess(id);
  return (
    <MenuSub>
      <MenuSubTrigger icon={Sparkles}>
        {t("AI: {{level}}", { level: aiAccessLabel(effective) })}
      </MenuSubTrigger>
      <MenuSubContent aria-label={t("AI access")}>
        <MenuRadioGroup
          value={effective}
          onValueChange={(value) => {
            const level = AI_ACCESS_LEVELS.find((l) => l === value);
            if (level !== undefined) setAiAccess(doc, id, level);
          }}
        >
          {AI_ACCESS_LEVELS.map((level, index) => (
            <MenuRadioItem key={level} value={level} disabled={index < inherited}>
              {aiAccessLabel(level)}
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
        {inherited > 0 && <MenuLabel>{t("Restricted by a parent folder")}</MenuLabel>}
      </MenuSubContent>
    </MenuSub>
  );
}
