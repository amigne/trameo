/**
 * Changing the type of a property (ADR 0017, slice 4): the "Type" sub-menu of a property
 * and the window that confirms a change losing values.
 */
import {
  Button,
  Dialog,
  MenuItem,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
} from "@trameo/ui";
import {
  isComputedType,
  isKnownPropertyType,
  type KnownPropertyType,
  type Person,
  PROPERTY_TYPES,
  type PropertyRecord,
  planRetype,
  type RetypePlan,
  retype,
} from "@trameo/workspace";
import { Shapes } from "lucide-react";
import { useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { usePageTitles } from "./page-titles.ts";
import { useMembers } from "./people.ts";
import { PROPERTY_TYPE_LABEL } from "./properties.tsx";
import { notify } from "./toasts.tsx";

interface Question {
  doc: Y.Doc;
  property: PropertyRecord;
  to: KnownPropertyType;
  plan: RetypePlan;
  people: readonly Person[];
  titles: (id: string) => string;
}

let question: Question | null = null;
const listeners = new Set<() => void>();
function setQuestion(next: Question | null) {
  question = next;
  for (const listener of listeners) listener();
}

function pages(n: number): string {
  return n === 1 ? t("1 page") : t("{{count}} pages", { count: n });
}

function apply(
  doc: Y.Doc,
  property: PropertyRecord,
  to: KnownPropertyType,
  people: readonly Person[],
  titles: (id: string) => string,
) {
  const done = retype(doc, property.id, to, people, titles);
  const label = PROPERTY_TYPE_LABEL[to].toLowerCase();
  notify(
    t("“{{name}}” is now of type {{type}}", { name: property.name, type: label }) +
      (done.converted > 0 ? t(": {{pages}} converted", { pages: pages(done.converted) }) : "") +
      (done.lost > 0 ? t(", {{pages}} emptied", { pages: pages(done.lost) }) : "") +
      ".",
  );
}

/**
 * Changes the type at once when no value is lost, else asks first. Person values convert
 * through the names of `people`, the members of the workspace (#23), relation values
 * through the pages' `titles` (#318).
 */
function askRetype(
  doc: Y.Doc,
  property: PropertyRecord,
  to: KnownPropertyType,
  people: readonly Person[],
  titles: (id: string) => string,
) {
  if (property.type === to) return;
  const plan = planRetype(doc, property.id, to, people, titles);
  if (plan.lost === 0 && plan.partial === 0) apply(doc, property, to, people, titles);
  else setQuestion({ doc, property, to, plan, people, titles });
}

/** "Type: …" sub-menu, for the menus of a property or a column. */
export function RetypeSub({ doc, property }: { doc: Y.Doc; property: PropertyRecord }) {
  const members = useMembers();
  const titles = usePageTitles();
  const current = isKnownPropertyType(property.type)
    ? PROPERTY_TYPE_LABEL[property.type]
    : property.type;
  // Computed (ADR 0022): no value to convert, the type stays.
  if (isComputedType(property.type)) {
    return (
      <MenuItem icon={Shapes} disabled>
        {t("Type: {{type}}", { type: current })}
      </MenuItem>
    );
  }
  return (
    <MenuSub>
      <MenuSubTrigger icon={Shapes}>{t("Type: {{type}}", { type: current })}</MenuSubTrigger>
      <MenuSubContent aria-label={t("Property type")}>
        <MenuRadioGroup
          value={property.type}
          onValueChange={(to) => {
            if (isKnownPropertyType(to)) askRetype(doc, property, to, members.people, titles);
          }}
        >
          {/* Nothing converts to files (#24) nor to a relation (#318): only a property
              of that type shows it. */}
          {PROPERTY_TYPES.filter(
            (type) =>
              ((type !== "files" && type !== "relation") || property.type === type) &&
              !isComputedType(type),
          ).map((type) => (
            <MenuRadioItem key={type} value={type}>
              {PROPERTY_TYPE_LABEL[type]}
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
      </MenuSubContent>
    </MenuSub>
  );
}

/** The confirmation window, mounted once in the application. */
export function RetypeDialog() {
  const q = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => question,
  );
  if (!q) return null;
  const label = PROPERTY_TYPE_LABEL[q.to].toLowerCase();
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && setQuestion(null)}
      title={t("Change “{{name}}” to {{type}}?", { name: q.property.name, type: label })}
    >
      <div className="flex flex-col gap-3">
        <ul className="list-disc pl-5 text-fg-muted">
          {q.plan.converted > 0 && (
            <li>{t("{{pages}}: value converted.", { pages: pages(q.plan.converted) })}</li>
          )}
          {q.plan.partial > 0 && (
            <li>
              {t("{{pages}}: only part of the value is kept.", { pages: pages(q.plan.partial) })}
            </li>
          )}
          {q.plan.lost > 0 && (
            <li className="text-danger">
              {t("{{pages}}: value impossible to convert, the property will stay empty.", {
                pages: pages(q.plan.lost),
              })}
            </li>
          )}
        </ul>
        <div className="flex justify-end gap-2">
          <Button onClick={() => setQuestion(null)}>{t("Cancel")}</Button>
          <Button
            variant="primary"
            onClick={() => {
              apply(q.doc, q.property, q.to, q.people, q.titles);
              setQuestion(null);
            }}
          >
            {t("Change the type")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
