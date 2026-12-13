/**
 * Settings window (#172): a wide dialog with side tabs grouped into sections on the left
 * and the selected tab's content on the right. On a narrow screen, the tabs give way to a
 * selector above the content.
 */
import { type KeyboardEvent, type ReactNode, useId, useRef, useState } from "react";
import { cn } from "../cn.ts";
import { useUiT } from "../i18n.ts";
import { Dialog } from "./Dialog.tsx";

export type SettingsTab = {
  id: string;
  label: string;
  icon?: ReactNode;
  content: ReactNode;
};

/** Tabs under a section label; a group without a label shows its tabs alone. */
export type SettingsGroup = { label?: string; tabs: SettingsTab[] };

export function SettingsDialog({
  open,
  onOpenChange,
  title,
  description,
  groups,
  initialTab,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  groups: SettingsGroup[];
  initialTab?: string | undefined;
}) {
  const t = useUiT();
  const baseId = useId();
  const visible = groups.filter((group) => group.tabs.length > 0);
  const tabs = visible.flatMap((group) => group.tabs);
  const [chosen, setChosen] = useState(initialTab);
  const current = tabs.find((tab) => tab.id === chosen) ?? tabs[0];
  const refs = useRef(new Map<string, HTMLButtonElement>());
  const tabId = (id: string) => `${baseId}-tab-${id}`;
  const panelId = `${baseId}-panel`;

  const select = (id: string, focus: boolean) => {
    setChosen(id);
    if (focus) refs.current.get(id)?.focus();
  };
  // Tabs pattern, vertical: arrows move and select, Home and End go to the ends.
  const onKeyDown = (event: KeyboardEvent) => {
    if (!current) return;
    const index = tabs.indexOf(current);
    const target =
      event.key === "ArrowDown"
        ? tabs[(index + 1) % tabs.length]
        : event.key === "ArrowUp"
          ? tabs[(index - 1 + tabs.length) % tabs.length]
          : event.key === "Home"
            ? tabs[0]
            : event.key === "End"
              ? tabs[tabs.length - 1]
              : undefined;
    if (!target) return;
    event.preventDefault();
    select(target.id, true);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      {...(description ? { description } : {})}
      size="wide"
    >
      <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
        <div
          role="tablist"
          aria-orientation="vertical"
          aria-label={title}
          onKeyDown={onKeyDown}
          className="hidden w-52 shrink-0 flex-col gap-3 overflow-y-auto border-r border-border bg-bg-subtle px-2 py-3 sm:flex"
        >
          {visible.map((group, groupIndex) => {
            const labelId = `${baseId}-group-${groupIndex}`;
            return (
              <div key={group.label ?? groupIndex} role="presentation" className="flex flex-col">
                {group.label && (
                  <p
                    id={labelId}
                    aria-hidden
                    className="px-2 pb-1 text-[11px] font-semibold tracking-wide text-fg-faint uppercase"
                  >
                    {group.label}
                  </p>
                )}
                {group.tabs.map((tab) => {
                  const selected = tab.id === current?.id;
                  return (
                    <button
                      key={tab.id}
                      ref={(node) => {
                        if (node) refs.current.set(tab.id, node);
                        else refs.current.delete(tab.id);
                      }}
                      type="button"
                      role="tab"
                      id={tabId(tab.id)}
                      aria-selected={selected}
                      aria-controls={panelId}
                      {...(group.label ? { "aria-describedby": labelId } : {})}
                      tabIndex={selected ? 0 : -1}
                      onClick={() => select(tab.id, false)}
                      className={cn(
                        "flex h-8 items-center gap-2 rounded-md px-2 text-left text-[13px] [&_svg]:size-4 [&_svg]:shrink-0",
                        selected
                          ? "bg-bg-active font-medium text-fg"
                          : "text-fg-muted hover:bg-bg-hover hover:text-fg",
                      )}
                    >
                      {tab.icon}
                      <span className="truncate">{tab.label}</span>
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
        <div className="border-b border-border px-5 py-3 sm:hidden">
          <select
            aria-label={t("Settings section")}
            aria-controls={panelId}
            value={current?.id ?? ""}
            onChange={(event) => select(event.target.value, false)}
            className="h-8 w-full rounded-md border border-border bg-bg px-2.5 text-[13px] text-fg"
          >
            {visible.map((group) =>
              group.label ? (
                <optgroup key={group.label} label={group.label}>
                  {group.tabs.map((tab) => (
                    <option key={tab.id} value={tab.id}>
                      {tab.label}
                    </option>
                  ))}
                </optgroup>
              ) : (
                group.tabs.map((tab) => (
                  <option key={tab.id} value={tab.id}>
                    {tab.label}
                  </option>
                ))
              ),
            )}
          </select>
        </div>
        {current && (
          <div
            key={current.id}
            role="tabpanel"
            id={panelId}
            aria-labelledby={tabId(current.id)}
            className="min-h-0 min-w-0 flex-1 overflow-y-auto px-5 pt-4 pb-5"
          >
            <h3 className="mb-4 text-[14px] font-semibold text-fg">{current.label}</h3>
            <div className="flex flex-col gap-5">{current.content}</div>
          </div>
        )}
      </div>
    </Dialog>
  );
}
