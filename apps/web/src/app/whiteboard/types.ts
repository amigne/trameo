import type { FileHost } from "@trameo/editor";
import type * as Y from "yjs";

/** Exports of the board shown, for the menus around the canvas. */
export interface WhiteboardExporter {
  png(): Promise<Blob>;
  svg(): Promise<string>;
}

export interface PageChoice {
  readonly id: string;
  readonly title: string;
}

export interface WhiteboardCanvasProps {
  /** The whiteboard document (ADR 0029). */
  doc: Y.Doc;
  editable: boolean;
  files: FileHost | null;
  /** Name of exported files. */
  name: string;
  /** Pages to link to from a card; absent: no page cards. */
  pages?: ((query: string) => readonly PageChoice[]) | undefined;
  onReady?: ((exporter: WhiteboardExporter | null) => void) | undefined;
}
