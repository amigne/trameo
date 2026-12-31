/**
 * The scrolling of the tab bar (#1018): no scrollbar, but an arrow at each end that hides
 * tabs. The active tab is brought into view when it changes, and kept there while the bar
 * or its tabs change size, until the person scrolls.
 */
import { type DragEvent, type RefObject, useCallback, useEffect, useRef, useState } from "react";

/** Which ends hide tabs. */
export interface Hidden {
  readonly left: boolean;
  readonly right: boolean;
}

interface Extent {
  readonly scrollLeft: number;
  readonly scrollWidth: number;
  readonly clientWidth: number;
}

/** The ends of a list that hide something; a part of a pixel does not count. */
export function hiddenEnds({ scrollLeft, scrollWidth, clientWidth }: Extent): Hidden {
  return { left: scrollLeft > 1, right: scrollWidth - clientWidth - scrollLeft > 1 };
}

/** Where to scroll a list to show an item whole, or null when it already is. */
export function scrollToShow(
  list: Pick<Extent, "scrollLeft" | "clientWidth">,
  item: { readonly start: number; readonly width: number },
): number | null {
  if (item.start < list.scrollLeft || item.width > list.clientWidth) {
    return item.start === list.scrollLeft ? null : item.start;
  }
  const end = item.start + item.width;
  return end > list.scrollLeft + list.clientWidth ? end - list.clientWidth : null;
}

/** Where a dragged tab scrolls the list: held near an end, or past it. */
export function dragDirection(x: number, left: number, right: number): -1 | 0 | 1 {
  const edge = Math.min(48, (right - left) / 4);
  if (x < left + edge) return -1;
  return x > right - edge ? 1 : 0;
}

/** Share of the bar an arrow goes through at each click. */
const STEP = 0.75;
/** Held for this long, an arrow (ms) keeps scrolling, at this speed (px per ms). */
const HOLD = 350;
const SPEED = 0.9;

export function useTabStrip(
  list: RefObject<HTMLElement | null>,
  active: string | null,
  count: number,
) {
  const [hidden, setHidden] = useState<Hidden>({ left: false, right: false });
  /** The active tab stays in view until the person scrolls the bar. */
  const following = useRef(true);
  const frame = useRef(0);
  const timer = useRef(0);
  const direction = useRef<-1 | 0 | 1>(0);
  const held = useRef(false);

  const measure = useCallback(() => {
    if (!list.current) return;
    const next = hiddenEnds(list.current);
    setHidden((old) => (old.left === next.left && old.right === next.right ? old : next));
  }, [list]);

  const follow = useCallback(() => {
    const strip = list.current;
    const tab = strip?.querySelector<HTMLElement>("[role=tab][aria-selected=true]");
    if (!strip || !tab || !following.current) return;
    const start = tab.getBoundingClientRect().left - strip.getBoundingClientRect().left;
    const to = scrollToShow(strip, {
      start: Math.round(start + strip.scrollLeft),
      width: tab.offsetWidth,
    });
    if (to !== null) strip.scrollLeft = to;
  }, [list]);

  const stop = useCallback(() => {
    window.clearTimeout(timer.current);
    cancelAnimationFrame(frame.current);
    direction.current = 0;
  }, []);

  /** Scrolls towards an end until `stop`. */
  const run = useCallback(
    (towards: -1 | 1) => {
      if (direction.current === towards) return;
      stop();
      following.current = false;
      direction.current = towards;
      let before = performance.now();
      const step = (now: number) => {
        if (!list.current || direction.current !== towards) return;
        list.current.scrollLeft += towards * SPEED * Math.max(0, now - before);
        before = now;
        frame.current = requestAnimationFrame(step);
      };
      frame.current = requestAnimationFrame(step);
    },
    [list, stop],
  );

  // biome-ignore lint/correctness/useExhaustiveDependencies: another tab shown, opened or closed.
  useEffect(() => {
    following.current = true;
    follow();
    measure();
  }, [active, count, follow, measure]);

  // The bar and its tabs change size: the window, the sidebar, a title that arrives.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `count` renews the tabs observed.
  useEffect(() => {
    const strip = list.current;
    if (!strip) return;
    const observer = new ResizeObserver(() => {
      follow();
      measure();
    });
    observer.observe(strip);
    for (const tab of strip.children) observer.observe(tab);
    return () => observer.disconnect();
  }, [list, count, follow, measure]);

  // The bar is only there once the tabs of the account are read.
  const shown = count > 0;
  // biome-ignore lint/correctness/useExhaustiveDependencies: `shown` gives the element.
  useEffect(() => {
    const strip = list.current;
    if (!strip) return;
    const byHand = () => {
      following.current = false;
    };
    // A wheel that only turns up and down scrolls the bar sideways.
    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey || strip.scrollWidth <= strip.clientWidth) return;
      byHand();
      if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return;
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? strip.clientWidth : 1;
      strip.scrollLeft += event.deltaY * unit;
      event.preventDefault();
    };
    strip.addEventListener("wheel", onWheel, { passive: false });
    strip.addEventListener("touchmove", byHand, { passive: true });
    strip.addEventListener("scroll", measure, { passive: true });
    return () => {
      strip.removeEventListener("wheel", onWheel);
      strip.removeEventListener("touchmove", byHand);
      strip.removeEventListener("scroll", measure);
    };
  }, [list, shown, measure]);

  useEffect(() => stop, [stop]);
  // An arrow that is no longer shown is no longer held.
  useEffect(() => {
    if (!(direction.current === -1 ? hidden.left : hidden.right)) stop();
  }, [hidden, stop]);

  /** What an arrow does: a click goes several tabs further, a long press keeps scrolling. */
  const arrow = (towards: -1 | 1) => ({
    onPointerDown: (event: { button: number }) => {
      if (event.button !== 0) return;
      held.current = false;
      timer.current = window.setTimeout(() => {
        held.current = true;
        run(towards);
      }, HOLD);
    },
    onPointerUp: stop,
    onPointerLeave: stop,
    onPointerCancel: stop,
    onClick: () => {
      stop();
      const strip = list.current;
      if (!strip || held.current) {
        held.current = false;
        return;
      }
      following.current = false;
      const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      strip.scrollBy({
        left: towards * strip.clientWidth * STEP,
        behavior: calm ? "auto" : "smooth",
      });
    },
  });

  /**
   * A tab dragged over the bar: near an end, the bar scrolls. Browsers repeat the event while
   * the tab is held there: without it for a while, the tab has left the bar.
   */
  const onDragOver = (event: DragEvent) => {
    const strip = list.current;
    if (!strip) return;
    const { left, right } = strip.getBoundingClientRect();
    const towards = dragDirection(event.clientX, left, right);
    if (towards === 0) return stop();
    run(towards);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(stop, 500);
  };

  return { hidden, arrow, onDragOver, stop };
}
