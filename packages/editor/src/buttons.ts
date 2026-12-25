/**
 * Button blocks that run an automation (#250): the editor receives a `ButtonHost` from the
 * application, which knows the page, its automations and the network. Blocks read it from
 * the editor's storage, like the `PeopleHost`.
 */
import { type Editor, Extension } from "@tiptap/core";

export interface ButtonAutomation {
  readonly id: string;
  readonly name: string;
}

/** What a button shows to the person reading the page. */
export interface ButtonState {
  readonly automationId: string | null;
  readonly name: string;
  /** Whether they can click; otherwise why not: no_right, paused, suspended, missing,
   * not_a_button (it would act with its author's rights), not_linked (to choose again),
   * offline. */
  readonly canClick: boolean;
  readonly reason: string | null;
  readonly canSeeLog: boolean;
  /** Copied from another page, or its automation written back after another choice: ask
   * before running, with the name of the automation. */
  readonly confirm: boolean;
}

export type ButtonOutcome =
  | { readonly state: "running" }
  | { readonly state: "done" }
  /** Run on the device as far as it could; the server finishes it when the network is
   * back (#246). */
  | { readonly state: "queued" }
  | { readonly state: "failed"; readonly error: string };

export interface ButtonHost {
  /** Automations a button can run (the page's workspace); empty for who cannot choose. */
  automations(): readonly ButtonAutomation[];
  /** Notifies when the automations, the network or a button's state may have changed. */
  subscribe(listener: () => void): () => void;
  /** The button's state for this person, or null while unknown. */
  state(blockId: string): ButtonState | null;
  /** Reads the button's state again, once its settings changed (they reach the server
   * with the page). */
  reload(blockId: string): void;
  /** Tells the server which automation a button runs, before it is written in the page
   * (null: none any more):
   * false when it could not (no network, or not an automation this person manages). */
  link(blockId: string, automationId: string | null): Promise<boolean>;
  /** A click: resolves once the run ended (or failed to start). `confirmed`: the
   * automation the person was asked about first (`ButtonState.confirm`). */
  click(blockId: string, confirmed: string | null): Promise<ButtonOutcome>;
  /** Opens the run log of an automation (for who can see it). */
  openLog(automationId: string): void;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoButtons: { host: ButtonHost | null };
  }
}

export const ButtonSupport = Extension.create<{ host: ButtonHost | null }>({
  name: "trameoButtons",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function buttonHostOf(editor: Editor): ButtonHost | null {
  return editor.storage.trameoButtons?.host ?? null;
}
