import { Button, cn, Kbd } from "@trameo/ui";
import {
  ChevronsUpDown,
  House,
  Monitor,
  Moon,
  PanelLeftClose,
  Plus,
  Search,
  Settings,
  Sun,
  Trash2,
} from "lucide-react";
import type { ComponentType, ReactNode } from "react";
import { navigate } from "./navigation.ts";
import { createAndOpen, PageTree } from "./PageTree.tsx";
import type { Theme } from "./theme.ts";
import { useWorkspace } from "./workspace.tsx";

interface SidebarProps {
  onCollapse: () => void;
  theme: Theme;
  onCycleTheme: () => void;
  currentPageId: string | null;
  trashOpen: boolean;
}

const themeIcon: Record<Theme, ComponentType<{ className?: string }>> = {
  system: Monitor,
  light: Sun,
  dark: Moon,
};

const themeLabel: Record<Theme, string> = {
  system: "Thème : système",
  light: "Thème : clair",
  dark: "Thème : sombre",
};

export function Sidebar({
  onCollapse,
  theme,
  onCycleTheme,
  currentPageId,
  trashOpen,
}: SidebarProps) {
  const { info, doc, tree, loaded } = useWorkspace();
  const ThemeIcon = themeIcon[theme];
  const name = info?.name ?? "Trameo";
  const trashCount = tree.trash.length;
  return (
    <nav
      aria-label="Navigation principale"
      className="flex h-full w-64 shrink-0 flex-col border-r border-border bg-bg-subtle"
    >
      <div className="flex items-center gap-1 px-2 pt-2">
        <div className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5">
          <span className="grid size-5 shrink-0 place-items-center rounded bg-accent text-[11px] font-semibold text-accent-fg">
            {name.trim().charAt(0).toUpperCase() || "T"}
          </span>
          <span className="truncate font-medium">{name}</span>
          <ChevronsUpDown className="ml-auto size-3.5 shrink-0 text-fg-faint" />
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Replier la barre latérale"
          title="Replier (Ctrl+\)"
          onClick={onCollapse}
        >
          <PanelLeftClose className="size-4" />
        </Button>
      </div>

      <div className="flex flex-col gap-px px-2 pt-2">
        <NavItem icon={Search} trailing={<Kbd>Ctrl K</Kbd>} muted>
          Rechercher
        </NavItem>
        <NavItem icon={House} onClick={() => navigate("/")}>
          Accueil
        </NavItem>
      </div>

      <section className="flex min-h-0 flex-1 flex-col px-2 pt-5">
        <div className="group flex h-6 shrink-0 items-center px-2">
          <h2 className="text-[11px] font-medium tracking-wide text-fg-faint uppercase">Pages</h2>
          {doc && (
            <Button
              variant="ghost"
              size="icon"
              aria-label="Nouvelle page"
              title="Nouvelle page"
              className="ml-auto size-5 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
              onClick={() => createAndOpen(doc, null)}
            >
              <Plus className="size-3.5" />
            </Button>
          )}
        </div>
        <div className="-mx-2 min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          {doc && loaded ? (
            <>
              <PageTree doc={doc} tree={tree} currentPageId={currentPageId} />
              <NavItem icon={Plus} muted onClick={() => createAndOpen(doc, null)}>
                Nouvelle page
              </NavItem>
            </>
          ) : (
            <p className="px-2 py-1 text-[13px] text-fg-faint">Chargement…</p>
          )}
        </div>
      </section>

      <div className="flex flex-col gap-px border-t border-border p-2">
        <NavItem
          icon={Trash2}
          active={trashOpen}
          onClick={() => navigate("/corbeille")}
          trailing={
            trashCount > 0 ? (
              <span className="text-[11px] text-fg-faint tabular-nums">{trashCount}</span>
            ) : undefined
          }
        >
          Corbeille
        </NavItem>
        <NavItem icon={Settings} muted>
          Réglages
        </NavItem>
        <NavItem icon={ThemeIcon} onClick={onCycleTheme}>
          {themeLabel[theme]}
        </NavItem>
      </div>
    </nav>
  );
}

function NavItem({
  icon: Icon,
  children,
  trailing,
  active = false,
  muted = false,
  onClick,
}: {
  icon: ComponentType<{ className?: string }>;
  children: ReactNode;
  trailing?: ReactNode;
  active?: boolean;
  muted?: boolean;
  onClick?: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex h-7 w-full items-center gap-2 rounded-md px-2 text-left text-[13px] transition-colors duration-150",
        active
          ? "bg-bg-active font-medium text-fg"
          : "text-fg-muted hover:bg-bg-hover hover:text-fg",
        muted && !active && "text-fg-faint",
      )}
    >
      <Icon className="size-4 shrink-0" />
      <span className="truncate">{children}</span>
      {trailing && <span className="ml-auto">{trailing}</span>}
    </button>
  );
}
