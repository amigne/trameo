/**
 * Moving a property by its handle, with the mouse or a finger: in the list of the
 * workspace (#395) and in a page (#396).
 */
import {
  type PointerEvent as ReactPointerEvent,
  type RefObject,
  useEffect,
  useRef,
  useState,
} from "react";
import { t } from "./i18n.ts";
import { autoScrollStep, dropIndex, restingStreak, rowAt } from "./property-order.ts";
import { notify } from "./toasts.tsx";

export interface PropertyHandle {
  onPointerDown: (event: ReactPointerEvent<HTMLElement>) => void;
  onPointerMove: (event: ReactPointerEvent<HTMLElement>) => void;
  onPointerUp: () => void;
  onPointerCancel: () => void;
}

/**
 * `order`: the ids of the rows, children of the element given `ref` that carry
 * `data-property-id`. `onMove` puts a property right before the target, or right after it.
 */
export function usePropertyDrag<T extends HTMLElement>(
  order: readonly string[],
  onMove: (id: string, target: string, after: boolean) => void,
): {
  ref: RefObject<T | null>;
  handle: (id: string) => PropertyHandle;
  dragged: string | null;
  /** Where the dragged property would land, seen from this row. */
  drop: (id: string) => "before" | "after" | null;
} {
  const ref = useRef<T>(null);
  const [dragged, setDragged] = useState<string | null>(null);
  const [dropAt, setDropAt] = useState<{ target: string; after: boolean } | null>(null);
  // Held near the top or bottom of the page, a dragged property scrolls the list (#405).
  const pointerY = useRef<number | null>(null);
  const resting = useRef<{ id: string; count: number } | null>(null);
  useEffect(() => {
    const list = ref.current;
    const scroller = list?.closest<HTMLElement>("[data-tab-scroll]");
    if (!dragged || !list || !scroller) return;
    let frame = 0;
    const tick = () => {
      const y = pointerY.current;
      if (y !== null) {
        const box = scroller.getBoundingClientRect();
        const step = autoScrollStep(y, box.top, box.bottom);
        const before = scroller.scrollTop;
        if (step !== 0) scroller.scrollTop += step;
        if (scroller.scrollTop !== before) {
          const at = rowAt(list, y);
          if (at) setDropAt(at);
        }
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      pointerY.current = null;
    };
  }, [dragged]);
  const end = () => {
    setDragged(null);
    setDropAt(null);
  };
  const handle = (id: string): PropertyHandle => ({
    onPointerDown: (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.currentTarget.setPointerCapture(event.pointerId);
      setDragged(id);
      setDropAt(null);
    },
    onPointerMove: (event) => {
      if (dragged !== id || !ref.current) return;
      pointerY.current = event.clientY;
      const at = rowAt(ref.current, event.clientY);
      if (at) setDropAt(at);
    },
    onPointerUp: () => {
      if (dragged === id && dropAt) {
        const moved = dropIndex(order, id, dropAt.target, dropAt.after) !== null;
        if (moved) onMove(id, dropAt.target, dropAt.after);
        resting.current = restingStreak(resting.current, id, moved);
        if (resting.current?.count === 3) {
          resting.current = null;
          notify(t("It was doing just fine where it was."));
        }
      }
      end();
    },
    onPointerCancel: end,
  });
  const drop = (id: string) =>
    dropAt?.target === id && dragged !== null && dragged !== id
      ? dropAt.after
        ? "after"
        : "before"
      : null;
  return { ref, handle, dragged, drop };
}
