/**
 * The text of a `<summary>` in Markdown (#525): raw HTML, where Markdown escapes do
 * nothing. A `<` of the text is written `&lt;`, but for the tags of marks. Same rule on
 * the server (`blocks/core.py`, `summary_html`).
 */
const SUMMARY_LT = /\\<|<(?!\/?(?:u|mark|sup|sub)>)/g;

export function summaryHtml(text: string): string {
  return text.replace(SUMMARY_LT, "&lt;");
}
