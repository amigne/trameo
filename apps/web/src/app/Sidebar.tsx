import { Button, cn, Kbd } from "@trameo/ui";
import {
  ChevronsUpDown,
  FileText,
  House,
  Monitor,
  Moon,
  PanelLeftClose,
  Plus,
  Search,
  Settings,
  Star,
  Sun,
  Trash2,
} from "lucide-react";
import type { ComponentType, ReactNode } from "react";
import { DEMO_PAGES, navigateToPage } from "./navigation.ts";
import type { Theme } from "./theme.ts";

interface SidebarProps {
  onCollapse: () => void;
  theme: Theme;
  onCycleTheme: () => void;
  currentPageId: string;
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

export function Sidebar({ onCollapse, theme, onCycleTheme, currentPageId }: SidebarProps) {
  const ThemeIcon = themeIcon[theme];
  return (
    <nav
      aria-label="Navigation principale"
      className="flex h-full w-64 shrink-0 flex-col border-r border-border bg-bg-subtle"
    >
      <div className="flex items-center gap-1 px-2 pt-2">
        <button
          type="button"
          className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-bg-hover"
        >
          <span className="grid size-5 shrink-0 place-items-center rounded bg-accent text-[11px] font-semibold text-accent-fg">
            T
          </span>
          <span className="truncate font-medium">Mon espace</span>
          <ChevronsUpDown className="ml-auto size-3.5 shrink-0 text-fg-faint" />
        </button>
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
        <NavItem icon={Search} trailing={<Kbd>Ctrl K</Kbd>}>
          Rechercher
        </NavItem>
        <NavItem icon={House} onClick={() => navigateToPage("bienvenue")}>
          Accueil
        </NavItem>
      </div>

      <Section title="Favoris">
        <p className="px-2 py-1 text-[13px] text-fg-faint">Aucun favori</p>
      </Section>

      <Section
        title="Pages"
        action={
          <Button variant="ghost" size="icon" aria-label="Nouvelle page" className="size-5">
            <Plus className="size-3.5" />
          </Button>
        }
      >
        {DEMO_PAGES.map((page) => (
          <NavItem
            key={page.id}
            icon={FileText}
            active={page.id === currentPageId}
            onClick={() => navigateToPage(page.id)}
          >
            {page.title}
          </NavItem>
        ))}
      </Section>

      <div className="mt-auto flex flex-col gap-px border-t border-border p-2">
        <NavItem icon={Star}>Modèles</NavItem>
        <NavItem icon={Trash2}>Corbeille</NavItem>
        <NavItem icon={Settings}>Réglages</NavItem>
        <NavItem icon={ThemeIcon} onClick={onCycleTheme}>
          {themeLabel[theme]}
        </NavItem>
      </div>
    </nav>
  );
}

function Section({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="px-2 pt-5">
      <div className="group flex h-6 items-center px-2">
        <h2 className="text-[11px] font-medium tracking-wide text-fg-faint uppercase">{title}</h2>
        <div className="ml-auto opacity-0 transition-opacity group-hover:opacity-100">{action}</div>
      </div>
      <div className="flex flex-col gap-px">{children}</div>
    </section>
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
        muted && "text-fg-faint",
      )}
    >
      <Icon className="size-4 shrink-0" />
      <span className="truncate">{children}</span>
      {trailing && <span className="ml-auto">{trailing}</span>}
    </button>
  );
}
