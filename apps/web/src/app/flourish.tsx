/**
 * Small touches of the About window, the journal and the shell (#194). Nothing here writes
 * to the user's data, and every animation gives way to the system's "reduce motion" setting.
 */
import { type CSSProperties, useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { t } from "./i18n.ts";
import { notify } from "./toasts.tsx";

// --- Shared helpers --------------------------------------------------------------------

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** Typing in a field or the editor: keys there belong to the text. */
function inText(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
}

const SEQUENCE = [
  "arrowup",
  "arrowup",
  "arrowdown",
  "arrowdown",
  "arrowleft",
  "arrowright",
  "arrowleft",
  "arrowright",
  "b",
  "a",
];

/**
 * Follows the keys pressed one after the other; `true` once the whole sequence has been
 * typed. A wrong key starts over (from its own position when it opens the sequence).
 */
export function sequenceStep(position: number, key: string): { position: number; done: boolean } {
  const lower = key.toLowerCase();
  if (SEQUENCE[position] === lower) {
    const next = position + 1;
    return next === SEQUENCE.length ? { position: 0, done: true } : { position: next, done: false };
  }
  // "↑ ↑ ↑": the last two still count as the start.
  if (position === 2 && lower === "arrowup") return { position: 2, done: false };
  return { position: SEQUENCE[0] === lower ? 1 : 0, done: false };
}

// --- Confetti ----------------------------------------------------------------------------

const CONFETTI_COLORS = ["#3b5bdb", "#f59f00", "#e64980", "#12b886", "#7950f2", "#fab005"];

/** A short shower of confetti over the window; nothing when motion is reduced. */
export function confetti(count = 90): void {
  if (prefersReducedMotion() || typeof document === "undefined") return;
  const layer = document.createElement("div");
  layer.setAttribute("aria-hidden", "true");
  Object.assign(layer.style, {
    position: "fixed",
    inset: "0",
    pointerEvents: "none",
    overflow: "hidden",
    zIndex: "100",
  });
  document.body.appendChild(layer);
  const width = window.innerWidth;
  const height = window.innerHeight;
  let longest = 0;
  for (let index = 0; index < count; index++) {
    const piece = document.createElement("span");
    const size = 6 + Math.random() * 6;
    Object.assign(piece.style, {
      position: "absolute",
      left: `${Math.random() * width}px`,
      top: "-16px",
      width: `${size}px`,
      height: `${size * 0.45}px`,
      borderRadius: "1px",
      background: CONFETTI_COLORS[index % CONFETTI_COLORS.length],
    });
    layer.appendChild(piece);
    const duration = 1800 + Math.random() * 1600;
    const delay = Math.random() * 500;
    longest = Math.max(longest, duration + delay);
    const drift = (Math.random() - 0.5) * 240;
    const spin = (Math.random() - 0.5) * 1080;
    piece.animate?.(
      [
        { transform: "translate(0, 0) rotate(0deg)", opacity: 1 },
        {
          transform: `translate(${drift}px, ${height + 32}px) rotate(${spin}deg)`,
          opacity: 0.85,
        },
      ],
      { duration, delay, easing: "cubic-bezier(.2,.6,.4,1)", fill: "forwards" },
    );
  }
  window.setTimeout(() => layer.remove(), longest + 100);
}

// --- The loom ----------------------------------------------------------------------------

/** Warp threads (vertical) then weft threads (horizontal) of the Trameo logo, on 32×32. */
const WARP = [
  { x: 12, y1: 7, y2: 25 },
  { x: 20, y1: 7, y2: 19 },
];
const WEFT = [
  { y: 10, x1: 9, x2: 23 },
  { y: 16, x1: 9, x2: 23 },
  { y: 22, x1: 9, x2: 18 },
];
const WARP_MS = 500;
const WEFT_MS = 650;
const HOLD_MS = 900;
const FADE_MS = 450;

function Loom({ onDone }: { onDone: () => void }) {
  const reduced = prefersReducedMotion();
  const [leaving, setLeaving] = useState(false);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    const total = reduced ? 1400 : WARP.length * WARP_MS + WEFT.length * WEFT_MS + HOLD_MS;
    const fade = window.setTimeout(() => setLeaving(true), total);
    const end = window.setTimeout(() => done.current(), total + FADE_MS);
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") done.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(fade);
      window.clearTimeout(end);
      window.removeEventListener("keydown", onKey);
    };
  }, [reduced]);

  const thread = (index: number, length: number, duration: number) =>
    reduced
      ? {}
      : {
          strokeDasharray: length,
          strokeDashoffset: length,
          animation: `trameo-loom-draw ${duration}ms ease-in-out ${index}ms forwards`,
        };

  return createPortal(
    <div
      aria-hidden
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 100,
        display: "grid",
        placeItems: "center",
        pointerEvents: "none",
        background: "color-mix(in srgb, var(--color-bg, #fff) 55%, transparent)",
        opacity: leaving ? 0 : 1,
        transition: `opacity ${FADE_MS}ms ease`,
      }}
    >
      <style>{`
        @keyframes trameo-loom-draw { to { stroke-dashoffset: 0; } }
        @keyframes trameo-loom-in { from { transform: scale(.85); opacity: 0; } }
        @keyframes trameo-loom-shuttle {
          0% { opacity: 0; transform: translateX(0); }
          1% { opacity: 1; transform: translateX(0); }
          95% { opacity: 1; transform: translateX(var(--trameo-run)); }
          100% { opacity: 0; transform: translateX(var(--trameo-run)); }
        }
      `}</style>
      <svg
        role="img"
        aria-label="Trameo"
        viewBox="0 0 32 32"
        style={{
          width: "min(240px, 50vw)",
          height: "min(240px, 50vw)",
          filter: "drop-shadow(0 12px 32px rgb(0 0 0 / .25))",
          animation: reduced ? undefined : "trameo-loom-in 300ms ease-out",
        }}
      >
        <rect width="32" height="32" rx="8" fill="#3b5bdb" />
        <g stroke="#fff" strokeWidth="2" strokeLinecap="round" opacity=".95" fill="none">
          {WARP.map((line, index) => (
            <line
              key={`warp-${line.x}`}
              x1={line.x}
              x2={line.x}
              y1={line.y1}
              y2={line.y2}
              style={thread(index * WARP_MS, line.y2 - line.y1, WARP_MS)}
            />
          ))}
          {WEFT.map((line, index) => (
            <line
              key={`weft-${line.y}`}
              x1={line.x1}
              x2={line.x2}
              y1={line.y}
              y2={line.y}
              style={thread(WARP.length * WARP_MS + index * WEFT_MS, line.x2 - line.x1, WEFT_MS)}
            />
          ))}
        </g>
        {!reduced &&
          WEFT.map((line, index) => (
            <circle
              key={`shuttle-${line.y}`}
              cx={line.x1}
              cy={line.y}
              r="1.3"
              fill="#fab005"
              style={
                {
                  "--trameo-run": `${line.x2 - line.x1}px`,
                  opacity: 0,
                  animation: `trameo-loom-shuttle ${WEFT_MS}ms ease-in-out ${
                    WARP.length * WARP_MS + index * WEFT_MS
                  }ms both`,
                } as CSSProperties
              }
            />
          ))}
      </svg>
    </div>,
    document.body,
  );
}

/** Listens, outside the editor and the fields, for a sequence of keys that opens the loom. */
export function LoomListener() {
  const [open, setOpen] = useState(false);
  const position = useRef(0);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || inText(event.target)) {
        position.current = 0;
        return;
      }
      const step = sequenceStep(position.current, event.key);
      position.current = step.position;
      if (step.done) setOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return open ? <Loom onDone={() => setOpen(false)} /> : null;
}

/** A pasted script address (`javascript:`), as a bare address, a Markdown link or an HTML one. */
const SCRIPT_LINK = /(^|\]\(|href\s*=\s*["']?)\s*javascript:/i;

/** Whether a paste carries a script address, which the editor turns into plain text. */
export function pastesScriptLink(text: string, html: string): boolean {
  return SCRIPT_LINK.test(text.trim()) || SCRIPT_LINK.test(html);
}

/** Answers, without changing the paste, someone pasting a script address into a page. */
export function ScriptLinkListener() {
  useEffect(() => {
    const onPaste = (event: ClipboardEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      if (!target?.closest(".ProseMirror") || !event.clipboardData) return;
      const text = event.clipboardData.getData("text/plain");
      const html = event.clipboardData.getData("text/html");
      if (pastesScriptLink(text, html)) notify("Bien essayé.", "info", { duration: 2500 });
    };
    window.addEventListener("paste", onPaste, true);
    return () => window.removeEventListener("paste", onPaste, true);
  }, []);
  return null;
}

// --- First launch of an application ------------------------------------------------------

/** Side of the cloth, in threads. */
export const CLOTH = 11;
const THREADS = Array.from({ length: CLOTH }, (_, index) => index);

/** Whether the crossing of weft row `row` and warp column `column` belongs to the "T". */
export function inLetter(row: number, column: number): boolean {
  const bar = row >= 2 && row <= 3 && column >= 2 && column <= 8;
  const stem = row >= 4 && row <= 8 && column >= 4 && column <= 6;
  return bar || stem;
}

const WEAVE_KEY = "trameo.native.woven";
let firstWeave: boolean | undefined;

/** `true` only the very first time it is asked on this device (then remembered). */
export function isFirstLaunch(storage: Pick<Storage, "getItem" | "setItem"> | undefined): boolean {
  if (firstWeave === undefined) {
    try {
      firstWeave = Boolean(storage) && !storage?.getItem(WEAVE_KEY);
      storage?.setItem(WEAVE_KEY, "1");
    } catch {
      firstWeave = false;
    }
  }
  return firstWeave;
}

/** For the tests: forgets what was decided. */
export function resetFirstLaunch(): void {
  firstWeave = undefined;
}

const ROW_MS = 75;
const WEAVE_HOLD_MS = 550;
const WEAVE_FADE_MS = 350;

/**
 * The first time an application starts, a small cloth is woven row after row, the shuttle
 * going back and forth, and a "T" shows in it. A tap or a key ends it.
 */
export function FirstWeave() {
  const [open, setOpen] = useState(() =>
    isFirstLaunch(typeof localStorage === "undefined" ? undefined : localStorage),
  );
  const [leaving, setLeaving] = useState(false);
  const reduced = prefersReducedMotion();

  useEffect(() => {
    if (!open) return;
    const total = reduced ? 900 : CLOTH * ROW_MS + ROW_MS * 2 + WEAVE_HOLD_MS;
    const fade = window.setTimeout(() => setLeaving(true), total);
    const end = window.setTimeout(() => setOpen(false), total + (reduced ? 0 : WEAVE_FADE_MS));
    const skip = () => setOpen(false);
    window.addEventListener("keydown", skip);
    return () => {
      window.clearTimeout(fade);
      window.clearTimeout(end);
      window.removeEventListener("keydown", skip);
    };
  }, [open, reduced]);

  if (!open) return null;
  const size = 10;
  const cells = [];
  for (let row = 0; row < CLOTH; row++) {
    for (let column = 0; column < CLOTH; column++) {
      // The shuttle goes left to right, then back.
      const along = row % 2 === 0 ? column : CLOTH - 1 - column;
      const delay = row * ROW_MS + (along * ROW_MS) / CLOTH;
      const appear: CSSProperties = reduced
        ? {}
        : { opacity: 0, animation: `trameo-weave-in 140ms ease-out ${delay}ms forwards` };
      const x = column * size;
      const y = row * size;
      cells.push(
        <g key={`${row}-${column}`} style={appear}>
          <rect
            x={x}
            y={y + 2}
            width={size}
            height={size - 4}
            fill={inLetter(row, column) ? "#fff" : "#5c7cfa"}
          />
          {/* Over and under: on every other crossing, the warp thread passes on top. */}
          {(row + column) % 2 === 1 && (
            <rect
              x={x + 2}
              y={y}
              width={size - 4}
              height={size}
              fill={inLetter(row, column) ? "#dbe4ff" : "#91a7ff"}
            />
          )}
        </g>,
      );
    }
  }
  return createPortal(
    <div
      aria-hidden
      onPointerDown={() => setOpen(false)}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 100,
        display: "grid",
        placeItems: "center",
        background: "var(--color-bg, #fff)",
        opacity: leaving ? 0 : 1,
        transition: `opacity ${WEAVE_FADE_MS}ms ease`,
      }}
    >
      <style>
        {
          "@keyframes trameo-weave-in { from { opacity: 0; transform: translateY(-2px); } to { opacity: 1; transform: none; } }"
        }
      </style>
      <svg
        role="img"
        aria-label="Trameo"
        viewBox={`-8 -8 ${CLOTH * size + 16} ${CLOTH * size + 16}`}
        style={{ width: "min(200px, 50vw)", height: "min(200px, 50vw)" }}
      >
        <rect
          x="-8"
          y="-8"
          width={CLOTH * size + 16}
          height={CLOTH * size + 16}
          rx="24"
          fill="#3b5bdb"
        />
        {/* The warp, strung before weaving. */}
        {THREADS.map((column) => (
          <rect
            key={`warp-${column}`}
            x={column * size + 2}
            y={0}
            width={size - 4}
            height={CLOTH * size}
            fill="#91a7ff"
            opacity=".45"
          />
        ))}
        {cells}
      </svg>
    </div>,
    document.body,
  );
}

/** Position of a crossing in the order the shuttle weaves the cloth (back and forth). */
export function weaveOrder(row: number, column: number): number {
  const along = row % 2 === 0 ? column : CLOTH - 1 - column;
  return row * CLOTH + along;
}

const UNSPOOL_CELL_MS = 8;
const UNSPOOL_PAUSE_MS = 300;
const UNSPOOL_HOLD_MS = 500;
const LONG_PRESS_MS = 700;

/**
 * When a crossing comes undone (`unspool`: the thread is pulled back from its loose end,
 * the last crossing first) or is woven again (`reweave`: in the order of the shuttle).
 */
export function unspoolDelay(row: number, column: number, phase: "unspool" | "reweave"): number {
  const order = weaveOrder(row, column);
  return (phase === "unspool" ? CLOTH * CLOTH - 1 - order : order) * UNSPOOL_CELL_MS;
}

/** The cloth with its "T", coming undone then woven again; a tap ends it. */
function Unspool({ onDone }: { onDone: () => void }) {
  const reduced = prefersReducedMotion();
  const [phase, setPhase] = useState<"unspool" | "reweave">("unspool");
  const [leaving, setLeaving] = useState(false);
  const cellsMs = CLOTH * CLOTH * UNSPOOL_CELL_MS;

  useEffect(() => {
    const timers: number[] = [];
    const at = (ms: number, run: () => void) => timers.push(window.setTimeout(run, ms));
    if (reduced) {
      at(900, onDone);
    } else {
      at(cellsMs + UNSPOOL_PAUSE_MS, () => setPhase("reweave"));
      const woven = 2 * (cellsMs + UNSPOOL_PAUSE_MS) + UNSPOOL_HOLD_MS;
      at(woven, () => setLeaving(true));
      at(woven + WEAVE_FADE_MS, onDone);
    }
    return () => {
      for (const timer of timers) window.clearTimeout(timer);
    };
  }, [reduced, cellsMs, onDone]);

  const size = 10;
  const side = CLOTH * size;
  const cells = [];
  for (let row = 0; row < CLOTH; row++) {
    for (let column = 0; column < CLOTH; column++) {
      const delay = unspoolDelay(row, column, phase);
      const motion: CSSProperties = reduced
        ? {}
        : phase === "unspool"
          ? { animation: `trameo-unspool-out 120ms ease-in ${delay}ms forwards` }
          : { opacity: 0, animation: `trameo-weave-in 140ms ease-out ${delay}ms forwards` };
      const x = column * size;
      const y = row * size;
      cells.push(
        <g key={`${phase}-${row}-${column}`} style={motion}>
          <rect
            x={x}
            y={y + 2}
            width={size}
            height={size - 4}
            fill={inLetter(row, column) ? "#fff" : "#5c7cfa"}
          />
          {(row + column) % 2 === 1 && (
            <rect
              x={x + 2}
              y={y}
              width={size - 4}
              height={size}
              fill={inLetter(row, column) ? "#dbe4ff" : "#91a7ff"}
            />
          )}
        </g>,
      );
    }
  }
  // The loose end: it grows while the cloth comes undone, and is taken back while it is woven.
  const thread: CSSProperties = reduced
    ? { strokeDashoffset: 0.4 }
    : {
        strokeDashoffset: phase === "unspool" ? 1 : 0,
        animation: `trameo-thread-${phase} ${cellsMs}ms linear forwards`,
      };
  return createPortal(
    <div
      aria-hidden
      onPointerDown={onDone}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 100,
        display: "grid",
        placeItems: "center",
        background: "var(--color-bg, #fff)",
        opacity: leaving ? 0 : 1,
        transition: `opacity ${WEAVE_FADE_MS}ms ease`,
      }}
    >
      <style>
        {[
          "@keyframes trameo-weave-in { from { opacity: 0; transform: translateY(-2px); } to { opacity: 1; transform: none; } }",
          "@keyframes trameo-unspool-out { from { opacity: 1; } to { opacity: 0; transform: translateY(3px); } }",
          "@keyframes trameo-thread-unspool { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }",
          "@keyframes trameo-thread-reweave { from { stroke-dashoffset: 0; } to { stroke-dashoffset: 1; } }",
        ].join("\n")}
      </style>
      <svg
        role="img"
        aria-label="Trameo"
        viewBox={`-56 -56 ${side + 112} ${side + 112}`}
        style={{ width: "min(260px, 65vw)", height: "min(260px, 65vw)", overflow: "visible" }}
      >
        <rect x="-8" y="-8" width={side + 16} height={side + 16} rx="24" fill="#3b5bdb" />
        {THREADS.map((column) => (
          <rect
            key={`warp-${column}`}
            x={column * size + 2}
            y={0}
            width={size - 4}
            height={side}
            fill="#91a7ff"
            opacity=".45"
          />
        ))}
        {cells}
        <path
          d={`M ${side} ${side - 4} C ${side + 22} ${side + 6}, ${side + 8} ${side + 26}, ${side + 26} ${side + 32} S ${side + 42} ${side + 44}, ${side + 50} ${side + 50}`}
          pathLength={1}
          fill="none"
          stroke="#5c7cfa"
          strokeWidth="5"
          strokeLinecap="butt"
          strokeDasharray="1 1"
          style={thread}
        />
      </svg>
    </div>,
    document.body,
  );
}

/**
 * The "T" of the sign-in screens. In the Android application, a long press on it pulls the
 * thread: the cloth comes undone, then is woven again.
 */
export function ThreadMark({ pullable }: { pullable: boolean }) {
  const [open, setOpen] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const close = useCallback(() => setOpen(false), []);
  const release = () => window.clearTimeout(timer.current);
  // A press still held when the screen goes away opens nothing.
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const press = pullable
    ? {
        onPointerDown: () => {
          release();
          timer.current = window.setTimeout(() => setOpen(true), LONG_PRESS_MS);
        },
        onPointerUp: release,
        onPointerLeave: release,
        onPointerCancel: release,
        onContextMenu: (event: { preventDefault: () => void }) => event.preventDefault(),
        style: { WebkitTouchCallout: "none", touchAction: "none" } as CSSProperties,
      }
    : {};
  return (
    <>
      <span
        {...press}
        className="grid size-7 select-none place-items-center rounded-md bg-accent text-[14px] font-semibold text-accent-fg"
      >
        T
      </span>
      {open && <Unspool onDone={close} />}
    </>
  );
}

// --- Journal -------------------------------------------------------------------------------

/** First release of Trameo in production (v0.1.0). */
export const FIRST_RELEASE_DAY = "2026-12-07";

/** Years since the first release when `day` (`2026-12-08`) is one of its anniversaries. */
export function anniversaryYears(day: string): number | null {
  const [year = 0] = day.split("-").map(Number);
  const first = Number(FIRST_RELEASE_DAY.slice(0, 4));
  if (day.slice(5) !== FIRST_RELEASE_DAY.slice(5) || year <= first) return null;
  return year - first;
}

/** On the journal page of an anniversary of the first release, a short word, once per view. */
export function JournalGreeting({ day, today }: { day: string; today: string }) {
  const years = anniversaryYears(day);
  useEffect(() => {
    if (years !== null && day === today) confetti();
  }, [years, day, today]);
  if (years === null) return null;
  return (
    <p className="mb-3 text-[13px] font-medium text-accent print:hidden" role="note">
      {t("Happy birthday, Trameo! {{count}} years today.", { count: years })}
    </p>
  );
}

// --- About window ------------------------------------------------------------------------

const CLICKS = 7;
const CLICK_GAP_MS = 1500;

/** Counts quick repeated clicks; calls `onReached` at the seventh one. */
export function useRepeatedClicks(onReached: () => void): () => void {
  const count = useRef(0);
  const last = useRef(0);
  return () => {
    const now = Date.now();
    count.current = now - last.current <= CLICK_GAP_MS ? count.current + 1 : 1;
    last.current = now;
    if (count.current >= CLICKS) {
      count.current = 0;
      onReached();
    }
  };
}
