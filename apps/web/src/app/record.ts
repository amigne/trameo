/** Helpers of the record view of a database (#71). */
import * as Y from "yjs";

/** Whether a content fragment holds more than empty paragraphs. */
export function hasContent(fragment: Y.XmlFragment): boolean {
  return fragment
    .toArray()
    .some(
      (node) =>
        !(node instanceof Y.XmlElement && node.nodeName === "paragraph" && node.length === 0),
    );
}
