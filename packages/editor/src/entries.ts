/**
 * Texts of module entries (ADR 0027): a slash item, a toolbar button or a context toolbar
 * keeps its English texts, marked with `msg`; they are translated when shown, in the
 * namespace of the module that brings them (its id).
 */
import { translate } from "@trameo/i18n";

const owners = new WeakMap<object, string>();

/** The module an entry comes from, if any. */
export function ownerOf(entry: object): string | undefined {
  return owners.get(entry);
}

/** Records the module an entry comes from (done by the registry). */
export function ownEntry(entry: object, namespace: string): void {
  owners.set(entry, namespace);
}

/** A text of an entry in the reader's language; as written for an entry of no module. */
export function shown(entry: object, text: string): string {
  const namespace = owners.get(entry);
  return namespace === undefined ? text : translate(namespace, text);
}
