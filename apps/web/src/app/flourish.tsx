/**
 * Small touches of the About window, the journal and the shell (#194). Nothing here writes
 * to the user's data, and every animation gives way to the system's "reduce motion" setting.
 */
import { type CSSProperties, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { t } from "./i18n.ts";

// --- Shared helpers --------------------------------------------------------------------

export function prefersReducedMotion(): boolean {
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

/** Releases of Trameo, oldest first. */
export const RELEASES: { version: string; day: string }[] = [
  { version: "0.1.0", day: FIRST_RELEASE_DAY },
];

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
