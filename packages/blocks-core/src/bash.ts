/**
 * Bash, more richly colored than highlight.js alone (#21). Its grammar only knows keywords,
 * strings, variables and comments; this one also tells apart the command of each
 * instruction, options, assignments, operators and redirections, paths, numbers and
 * addresses. Each gets its own class (`hljs-command`, `hljs-option`…, see `blocks.css`).
 */
import type { HLJSApi, Language, LanguageFn, Mode } from "highlight.js";
import base from "highlight.js/lib/languages/bash";

/** Reserved words that start a line without being commands. */
const RESERVED =
  "if|then|else|elif|fi|for|while|until|do|done|case|esac|in|function|select|time|coproc";

/** Where a command starts: line start, after `|`, `;`, `&`, `(`, `{`, `$(`, a backquote, or
 * after a word that runs the next one (`sudo`, `xargs`…). */
const COMMAND_START = String.raw`(?<=(?:^|[|;&({\x60]|\$\(|\b(?:then|do|else|sudo|doas|exec|xargs|nohup|env|time|watch|command|builtin)\b)[ \t]*)`;

const modes: Mode[] = [
  { scope: "link", match: /\bhttps?:\/\/[^\s'"`<>|;)]+/ },
  // `NAME=value` before a command, or alone.
  { scope: "assignment", match: /(?<=^|[\s;|&(])[A-Za-z_][A-Za-z0-9_]*(?==)/ },
  {
    scope: "command",
    match: new RegExp(`${COMMAND_START}(?!(?:${RESERVED})\\b)[A-Za-z_.~/][\\w.~/+@-]*`),
  },
  { scope: "option", match: /(?<=\s)--?[A-Za-z0-9][\w-]*/ },
  {
    scope: "operator",
    match: /\|\||&&|\|&?|;;|;|&(?![&>])|\d?>>|\d?>&\d?-?|&>>?|\d?>|<<<|<(?![<(])/,
  },
  { scope: "path", match: /(?<=^|[\s=:"'])(?:~|\.{1,2})?\/[\w.~/@%+-]*/ },
  { scope: "number", match: /(?<=^|[\s=:,(])-?\d+(?:\.\d+)?(?=$|[\s;,)|&])/ },
];

/** The grammar of highlight.js with the modes above. */
export const richBash: LanguageFn = (hljs: HLJSApi): Language => {
  const language = base(hljs);
  // Its path mode only consumes paths, without a class: ours colors them.
  const contains = (language.contains ?? []).filter(
    (mode) =>
      !(
        typeof mode === "object" &&
        mode.match instanceof RegExp &&
        !mode.scope &&
        mode.match.source.startsWith("(\\/")
      ),
  );
  // After comments, here-documents and strings (their content stays as is), before
  // variables: at the same position, the first mode listed wins.
  const at = contains.findIndex(
    (mode) =>
      typeof mode === "object" && (mode.scope === "variable" || mode.className === "variable"),
  );
  const index = at === -1 ? contains.length : at;
  return {
    ...language,
    contains: [...contains.slice(0, index), ...modes, ...contains.slice(index)],
  };
};
