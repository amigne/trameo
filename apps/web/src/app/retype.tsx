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
import { useMembers } from "./people.ts";
import { PROPERTY_TYPE_LABEL } from "./properties.tsx";
import { notify } from "./toasts.tsx";

interface Question {
  doc: Y.Doc;
  property: PropertyRecord;
  to: KnownPropertyType;
  plan: RetypePlan;
  people: readonly Person[];
}

let question: Question | null = null;
const listeners = new Set<() => void>();
function setQuestion(next: Question | null) {
  question = next;
  for (const listener of listeners) listener();
}

function pages(n: number): string {
  return n === 1 ? "1 page" : `${n} pages`;
}

function apply(
  doc: Y.Doc,
  property: PropertyRecord,
  to: KnownPropertyType,
  people: readonly Person[],
) {
  const done = retype(doc, property.id, to, people);
  const label = PROPERTY_TYPE_LABEL[to].toLowerCase();
  notify(
    `« ${property.name} » est maintenant de type ${label}` +
      (done.converted > 0 ? ` : ${pages(done.converted)} converties` : "") +
      (done.lost > 0 ? `, ${pages(done.lost)} vidées` : "") +
      ".",
  );
}

/**
 * Changes the type at once when no value is lost, else asks first. Person values convert
 * through the names of `people`, the members of the workspace (#23).
 */
export function askRetype(
  doc: Y.Doc,
  property: PropertyRecord,
  to: KnownPropertyType,
  people: readonly Person[],
) {
  if (property.type === to) return;
  const plan = planRetype(doc, property.id, to, people);
  if (plan.lost === 0 && plan.partial === 0) apply(doc, property, to, people);
  else setQuestion({ doc, property, to, plan, people });
}

/** "Type : …" sub-menu, for the menus of a property or a column. */
export function RetypeSub({ doc, property }: { doc: Y.Doc; property: PropertyRecord }) {
  const members = useMembers();
  const current = isKnownPropertyType(property.type)
    ? PROPERTY_TYPE_LABEL[property.type]
    : property.type;
  // Computed (ADR 0022): no value to convert, the type stays.
  if (isComputedType(property.type)) {
    return (
      <MenuItem icon={Shapes} disabled>
        Type : {current}
      </MenuItem>
    );
  }
  return (
    <MenuSub>
      <MenuSubTrigger icon={Shapes}>Type : {current}</MenuSubTrigger>
      <MenuSubContent aria-label="Type de la propriété">
        <MenuRadioGroup
          value={property.type}
          onValueChange={(to) => {
            if (isKnownPropertyType(to)) askRetype(doc, property, to, members.people);
          }}
        >
          {/* Nothing converts to files (#24): only a files property shows the type. */}
          {PROPERTY_TYPES.filter(
            (type) => (type !== "files" || property.type === "files") && !isComputedType(type),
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
      title={`Changer « ${q.property.name} » en ${label} ?`}
    >
      <div className="flex flex-col gap-3">
        <ul className="list-disc pl-5 text-fg-muted">
          {q.plan.converted > 0 && <li>{pages(q.plan.converted)} : valeur convertie.</li>}
          {q.plan.partial > 0 && (
            <li>{pages(q.plan.partial)} : une partie seulement de la valeur est gardée.</li>
          )}
          {q.plan.lost > 0 && (
            <li className="text-danger">
              {pages(q.plan.lost)} : valeur impossible à convertir, la propriété restera vide.
            </li>
          )}
        </ul>
        <div className="flex justify-end gap-2">
          <Button onClick={() => setQuestion(null)}>Annuler</Button>
          <Button
            variant="primary"
            onClick={() => {
              apply(q.doc, q.property, q.to, q.people);
              setQuestion(null);
            }}
          >
            Changer le type
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
