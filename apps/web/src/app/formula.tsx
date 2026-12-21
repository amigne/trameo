/**
 * Formula columns (#94, ADR 0040): the window to write a formula, and the messages of
 * its errors (shown there and in the cells).
 */

import { Button, Dialog } from "@trameo/ui";
import {
  FORMULA_FUNCTIONS,
  type FormulaError,
  MAX_FORMULA,
  type PropertyRecord,
  parseFormula,
  readProperties,
  setFormula,
} from "@trameo/workspace";
import { useMemo, useRef, useState } from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";

/** Message of a formula error, for the reader. */
export function formulaErrorMessage(error: FormulaError): string {
  switch (error.code) {
    case "property":
      return t("No property is named “{{name}}”.", { name: error.detail });
    case "function":
      return t("Unknown function: {{name}}.", { name: error.detail });
    case "arguments":
      return t("Wrong number of values given to {{name}}.", { name: error.detail });
    case "type":
      return t("A value does not have the expected type.");
    case "division":
      return t("Division by zero.");
    case "number":
      return t("The result is not a valid number.");
    case "date":
      return t("Invalid date: {{value}}.", { value: error.detail });
    case "unit":
      return t("Unknown unit: {{unit}}. Use minutes, hours, days, weeks, months or years.", {
        unit: error.detail,
      });
    case "length":
      return t("The formula builds a text that is too long.");
    case "cycle":
      return t("The formula depends on itself, through “{{name}}”.", { name: error.detail });
    default:
      return t("The formula is incomplete or misspelled.");
  }
}

function check(source: string): string | null {
  if (source.trim() === "") return null;
  try {
    parseFormula(source);
    return null;
  } catch (error) {
    return formulaErrorMessage(error as FormulaError);
  }
}

const quote = (name: string) => `prop("${name.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}")`;

/** Window to write the formula of a property. */
export function FormulaDialog({
  doc,
  property,
  onClose,
}: {
  doc: Y.Doc;
  property: PropertyRecord;
  onClose: () => void;
}) {
  const [source, setSource] = useState(property.formula);
  const field = useRef<HTMLTextAreaElement>(null);
  const error = check(source);
  const others = useMemo(
    () => readProperties(doc).properties.filter((p) => p.id !== property.id),
    [doc, property.id],
  );

  const insert = (text: string) => {
    const area = field.current;
    const start = area?.selectionStart ?? source.length;
    const end = area?.selectionEnd ?? source.length;
    const next = source.slice(0, start) + text + source.slice(end);
    setSource(next.slice(0, MAX_FORMULA));
    requestAnimationFrame(() => {
      area?.focus();
      area?.setSelectionRange(start + text.length, start + text.length);
    });
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={t("Formula of “{{name}}”", { name: property.name })}
      description={t("Computed from the other properties of each page.")}
    >
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (error) return;
          setFormula(doc, property.id, source.trim());
          onClose();
        }}
      >
        <textarea
          ref={field}
          autoFocus
          aria-label={t("Formula")}
          aria-invalid={error !== null}
          value={source}
          maxLength={MAX_FORMULA}
          rows={4}
          spellCheck={false}
          placeholder={'prop("Price") * prop("Quantity")'}
          onChange={(event) => setSource(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.currentTarget.form?.requestSubmit();
            }
          }}
          className="w-full rounded-md border border-border bg-bg px-2 py-1.5 font-mono text-[13px] outline-none focus:border-accent aria-[invalid=true]:border-danger"
        />
        <p role="status" className="min-h-5 text-[12px] text-danger">
          {error}
        </p>
        {others.length > 0 && (
          <section aria-label={t("Properties")} className="flex flex-col gap-1">
            <h3 className="text-[12px] text-fg-faint">{t("Properties")}</h3>
            <div className="flex flex-wrap gap-1">
              {others.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => insert(quote(p.name))}
                  className="rounded-md bg-bg-subtle px-1.5 py-0.5 hover:bg-bg-hover"
                >
                  {p.name}
                </button>
              ))}
            </div>
          </section>
        )}
        <section aria-label={t("Functions")} className="flex flex-col gap-1">
          <h3 className="text-[12px] text-fg-faint">{t("Functions")}</h3>
          <div className="flex flex-wrap gap-1">
            {FORMULA_FUNCTIONS.map((name) => (
              <button
                key={name}
                type="button"
                onClick={() => insert(`${name}(`)}
                className="rounded-md bg-bg-subtle px-1.5 py-0.5 font-mono text-[12px] hover:bg-bg-hover"
              >
                {name}
              </button>
            ))}
          </div>
        </section>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            {t("Cancel")}
          </Button>
          <Button type="submit" variant="primary" disabled={error !== null}>
            {t("Save")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
