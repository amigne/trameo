/** Short messages at the bottom of the screen (file refused, for example). */
import { cn } from "@trameo/ui";
import { X } from "lucide-react";
import { useSyncExternalStore } from "react";
import { t } from "./i18n.ts";

type Tone = "info" | "error";

interface Toast {
  id: number;
  message: string;
  tone: Tone;
}

let toasts: readonly Toast[] = [];
let nextId = 1;
const listeners = new Set<() => void>();

function emit(next: readonly Toast[]): void {
  toasts = next;
  for (const listener of listeners) listener();
}

export function dismiss(id: number): void {
  emit(toasts.filter((t) => t.id !== id));
}

export function notify(message: string, tone: Tone = "info"): void {
  const id = nextId++;
  emit([...toasts.slice(-3), { id, message, tone }]);
  window.setTimeout(() => dismiss(id), 8000);
}

export function Toaster() {
  const current = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => toasts,
  );
  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed right-4 bottom-4 z-50 flex max-w-sm flex-col gap-2"
    >
      {current.map((toast) => (
        <div
          key={toast.id}
          role={toast.tone === "error" ? "alert" : "status"}
          className={cn(
            "pointer-events-auto flex items-start gap-2 rounded-lg border bg-bg px-3 py-2 text-[13px] shadow-lg",
            toast.tone === "error" ? "border-danger/40 text-danger" : "border-border text-fg",
          )}
        >
          <span className="flex-1">{toast.message}</span>
          <button
            type="button"
            aria-label={t("Close the message")}
            onClick={() => dismiss(toast.id)}
            className="-mr-1 grid size-5 shrink-0 place-items-center rounded text-fg-muted hover:bg-bg-hover"
          >
            <X className="size-3.5" />
          </button>
        </div>
      ))}
    </div>
  );
}
