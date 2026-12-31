import {
  Button,
  cn,
  Kbd,
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
} from "@trameo/ui";
import type { TagSnapshot, TreeSnapshot } from "@trameo/workspace";
import {
  BookOpen,
  CalendarClock,
  CalendarDays,
  Check,
  ChevronsUpDown,
  Download,
  Eraser,
  FileCode,
  FileSpreadsheet,
  FolderPlus,
  House,
  Import,
  Info,
  Layers,
  LayoutTemplate,
  ListTree,
  LogOut,
  Monitor,
  Moon,
  NotebookPen,
  Package,
  PackageOpen,
  PanelLeftClose,
  Plus,
  Search,
  Settings,
  ShieldCheck,
  Sun,
  Table2,
  Trash2,
  UserRound,
  Users,
  Waypoints,
} from "lucide-react";
import { type ComponentType, type ReactNode, useEffect, useState } from "react";
import type * as Y from "yjs";
import { AboutDialog } from "./About.tsx";
import { AccountDialog, AdminDialog } from "./AccountDialogs.tsx";
import { BackupWarning } from "./Backups.tsx";
import { AdminInBrowserDialog, takeSettingsLink } from "./browser-only.tsx";
import { CsvImportDialog } from "./CsvImportDialog.tsx";
import { CleanupDialog } from "./cleanup.tsx";
import { collectionPath, createCollectionAndOpen, useCollections } from "./collections.tsx";
import { ExportDialog } from "./ExportDialog.tsx";
import { ImportDialog } from "./ImportDialog.tsx";
import { t } from "./i18n.ts";
import { useOpenJournal } from "./journal.tsx";
import { native } from "./native.ts";
import {
  graphPath,
  navigate,
  PROPERTIES_PATH,
  TEMPLATES_PATH,
  TRASH_PATH,
  tagPath,
} from "./navigation.ts";
import { NotificationsButton } from "./notifications.tsx";
import {
  createAndOpen,
  createDatabaseAndOpen,
  createFolderAndOpen,
  PageTree,
} from "./PageTree.tsx";
import { useOpenReadingList } from "./reading-list.tsx";
import { ReviewsDialog } from "./reviews.tsx";
import { useOpenScratchpad } from "./scratchpad.tsx";
import { useSession, useUser } from "./session.tsx";
import { shortcut } from "./shortcut.ts";
import { SidebarResizer, useSidebarWidth } from "./sidebar-width.tsx";
import { TagDot } from "./tags.tsx";
import type { Theme } from "./theme.ts";
import {
  CreateWorkspaceDialog,
  onOpenWorkspaceSettings,
  type SettingsTarget,
  WorkspaceDialog,
} from "./WorkspaceDialogs.tsx";
import { WorkspaceImportDialog } from "./WorkspaceImportDialog.tsx";
import { roleLabel, useWorkspace } from "./workspace.tsx";

interface SidebarProps {
  onCollapse: () => void;
  theme: Theme;
  onCycleTheme: () => void;
  currentPageId: string | null;
  currentTagId: string | null;
  trashOpen: boolean;
  graphOpen?: boolean;
  scratchpadOpen?: boolean;
  readingOpen?: boolean;
  propertiesOpen: boolean;
  templatesOpen: boolean;
  currentCollectionId?: string | null;
  /** Opens the search palette (Ctrl K). */
  onSearch?: (() => void) | undefined;
  /** A drawer over the page, on a phone (#92). */
  drawer?: boolean;
}

const themeIcon: Record<Theme, ComponentType<{ className?: string }>> = {
  system: Monitor,
  light: Sun,
  dark: Moon,
};

const themeLabel: Record<Theme, string> = {
  get system() {
    return t("Theme: system");
  },
  get light() {
    return t("Theme: light");
  },
  get dark() {
    return t("Theme: dark");
  },
};

export function Sidebar({
  onCollapse,
  theme,
  onCycleTheme,
  currentPageId,
  currentTagId,
  trashOpen,
  graphOpen = false,
  scratchpadOpen = false,
  readingOpen = false,
  propertiesOpen,
  templatesOpen,
  currentCollectionId,
  onSearch,
  drawer = false,
}: SidebarProps) {
  const { doc, tree, tags, loaded, canWrite } = useWorkspace();
  const openJournal = useOpenJournal();
  const openScratchpad = useOpenScratchpad();
  const openReadingList = useOpenReadingList();
  const ThemeIcon = themeIcon[theme];
  const trashCount = tree.trash.filter((page) => !page.erasing).length;
  const [width, resize, commitWidth, stepWidth] = useSidebarWidth();
  return (
    <nav
      aria-label={t("Main navigation")}
      className={cn(
        "relative flex h-full shrink-0 flex-col border-r border-border bg-bg-subtle print:hidden",
        drawer && "w-[min(18rem,85vw)] shadow-pop",
      )}
      style={drawer ? undefined : { width }}
    >
      {!drawer && (
        <SidebarResizer width={width} onResize={resize} onCommit={commitWidth} onStep={stepWidth} />
      )}
      <div className="flex items-center gap-1 px-2 pt-2">
        <WorkspaceSwitcher />
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Collapse the sidebar")}
          title={t("Collapse ({{keys}})", { keys: shortcut("\\", "+") })}
          onClick={onCollapse}
        >
          <PanelLeftClose className="size-4" />
        </Button>
      </div>

      <div className="flex flex-col gap-px px-2 pt-2">
        <NavItem icon={Search} trailing={<Kbd>{shortcut("K")}</Kbd>} onClick={onSearch}>
          {t("Search")}
        </NavItem>
        <NavItem icon={House} onClick={() => navigate("/")}>
          {t("Home")}
        </NavItem>
        <NotificationsButton />
        {openJournal && (
          <NavItem icon={CalendarDays} onClick={() => openJournal()}>
            {t("Today's journal")}
          </NavItem>
        )}
        {openScratchpad && (
          <div className="group relative">
            <NavItem icon={NotebookPen} active={scratchpadOpen} onClick={() => openScratchpad()}>
              {t("Scratchpad")}
            </NavItem>
            <Button
              variant="ghost"
              size="icon"
              aria-label={t("New scratchpad note")}
              title={t("New scratchpad note")}
              className="absolute top-1 right-1 size-5 opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
              onClick={() => openScratchpad(true)}
            >
              <Plus className="size-3.5" />
            </Button>
          </div>
        )}
        {openReadingList && (
          <NavItem icon={BookOpen} active={readingOpen} onClick={openReadingList}>
            {t("Reading list")}
          </NavItem>
        )}
        <NavItem icon={Waypoints} active={graphOpen} onClick={() => navigate(graphPath(null))}>
          {t("Graph")}
        </NavItem>
      </div>

      <section className="flex min-h-0 flex-1 flex-col px-2 pt-5">
        <div className="group flex h-6 shrink-0 items-center px-2">
          <h2 className="text-[11px] font-medium tracking-wide text-fg-faint uppercase">
            {t("Pages")}
          </h2>
          {doc && canWrite && (
            <span className="ml-auto flex opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("New folder")}
                title={t("New folder")}
                className="size-5"
                onClick={() => createFolderAndOpen(doc, null)}
              >
                <FolderPlus className="size-3.5" />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("New page")}
                title={t("New page")}
                className="size-5"
                onClick={() => createAndOpen(doc, null)}
              >
                <Plus className="size-3.5" />
              </Button>
            </span>
          )}
        </div>
        <div className="-mx-2 min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          {doc && loaded ? (
            <>
              <PageTree
                doc={doc}
                tree={tree}
                tags={tags}
                currentPageId={currentPageId}
                readOnly={!canWrite}
              />
              {canWrite ? (
                <>
                  <NavItem icon={Plus} muted onClick={() => createAndOpen(doc, null)}>
                    {t("New page")}
                  </NavItem>
                  <NavItem icon={FolderPlus} muted onClick={() => createFolderAndOpen(doc, null)}>
                    {t("New folder")}
                  </NavItem>
                  <NavItem icon={Table2} muted onClick={() => createDatabaseAndOpen(doc, null)}>
                    {t("New database")}
                  </NavItem>
                </>
              ) : (
                !tree.first() && (
                  <p className="px-2 py-1 text-[13px] text-fg-faint">{t("No pages.")}</p>
                )
              )}
              <CollectionsSection
                doc={doc}
                canWrite={canWrite}
                currentId={currentCollectionId ?? null}
              />
              <TagsSection tags={tags} tree={tree} currentTagId={currentTagId} />
            </>
          ) : (
            <p className="px-2 py-1 text-[13px] text-fg-faint">{t("Loading…")}</p>
          )}
        </div>
      </section>

      <div className="flex flex-col gap-px border-t border-border p-2">
        <NavItem icon={ListTree} active={propertiesOpen} onClick={() => navigate(PROPERTIES_PATH)}>
          {t("Properties")}
        </NavItem>
        <NavItem
          icon={LayoutTemplate}
          active={templatesOpen}
          onClick={() => navigate(TEMPLATES_PATH)}
          trailing={
            tree.templates.length > 0 ? (
              <span className="text-[11px] text-fg-faint tabular-nums">
                {tree.templates.length}
              </span>
            ) : undefined
          }
        >
          {t("Templates")}
        </NavItem>
        <NavItem
          icon={Trash2}
          active={trashOpen}
          onClick={() => navigate(TRASH_PATH)}
          trailing={
            trashCount > 0 ? (
              <span className="text-[11px] text-fg-faint tabular-nums">{trashCount}</span>
            ) : undefined
          }
        >
          {t("Trash")}
        </NavItem>
        <NavItem icon={ThemeIcon} onClick={onCycleTheme}>
          {themeLabel[theme]}
        </NavItem>
        <AccountMenu />
      </div>
    </nav>
  );
}

/** Collections of the workspace (ADR 0020), and "Nouvelle collection". */
function CollectionsSection({
  doc,
  canWrite,
  currentId,
}: {
  doc: Y.Doc;
  canWrite: boolean;
  currentId: string | null;
}) {
  const collections = useCollections(doc);
  if (collections.length === 0 && !canWrite) return null;
  return (
    <section aria-labelledby="sidebar-collections" className="pt-4">
      <h2
        id="sidebar-collections"
        className="flex h-6 items-center px-2 text-[11px] font-medium tracking-wide text-fg-faint uppercase"
      >
        {t("Collections")}
      </h2>
      <ul className="flex flex-col gap-px">
        {collections.map((c) => (
          <li key={c.id}>
            <NavItem
              icon={Layers}
              active={c.id === currentId}
              onClick={() => navigate(collectionPath(c.id))}
            >
              {c.name}
            </NavItem>
          </li>
        ))}
        {canWrite && (
          <li>
            <NavItem icon={Plus} muted onClick={() => createCollectionAndOpen(doc)}>
              {t("New collection")}
            </NavItem>
          </li>
        )}
      </ul>
    </section>
  );
}

/** Tags of the workspace, with the number of pages (outside the trash) that carry them. */
function TagsSection({
  tags,
  tree,
  currentTagId,
}: {
  tags: TagSnapshot;
  tree: TreeSnapshot;
  currentTagId: string | null;
}) {
  if (tags.tags.length === 0) return null;
  return (
    <section aria-labelledby="sidebar-tags" className="pt-4">
      <h2
        id="sidebar-tags"
        className="flex h-6 items-center px-2 text-[11px] font-medium tracking-wide text-fg-faint uppercase"
      >
        {t("Tags")}
      </h2>
      <ul className="flex flex-col gap-px">
        {tags.tags.map((tag) => {
          const count = tree.tagged(tags.aliases(tag.id)).length;
          return (
            <li key={tag.id}>
              <NavItem
                icon={() => (
                  <span className="grid size-4 shrink-0 place-items-center">
                    <TagDot color={tag.color} />
                  </span>
                )}
                active={tag.id === tags.get(currentTagId ?? "")?.id}
                onClick={() => navigate(tagPath(tag.id))}
                trailing={
                  count > 0 ? (
                    <span className="text-[11px] text-fg-faint tabular-nums">{count}</span>
                  ) : undefined
                }
              >
                {tag.name}
              </NavItem>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Initial({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        "grid size-5 shrink-0 place-items-center rounded bg-accent text-[11px] font-semibold text-accent-fg",
        className,
      )}
    >
      {name.trim().charAt(0).toUpperCase() || "T"}
    </span>
  );
}

/** Name of the current workspace; opens the list of workspaces, creation and settings. */
function WorkspaceSwitcher() {
  const { info, workspaces, select, canWrite } = useWorkspace();
  const [dialog, setDialog] = useState<
    | "create"
    | "settings"
    | "import"
    | "csv"
    | "export"
    | "html"
    | "archive"
    | "restore"
    | "reviews"
    | "cleanup"
    | null
  >(null);
  const [target, setTarget] = useState<SettingsTarget | undefined>(undefined);
  useEffect(
    () =>
      onOpenWorkspaceSettings((next) => {
        setTarget(next);
        setDialog("settings");
      }),
    [],
  );
  const name = info?.name ?? "Trameo";
  return (
    <>
      <Menu>
        <MenuTrigger asChild>
          <button
            type="button"
            aria-label={t("Workspace: {{name}}. Switch workspace", { name })}
            className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-bg-hover"
          >
            <Initial name={name} />
            <span className="truncate font-medium">{name}</span>
            <ChevronsUpDown className="ml-auto size-3.5 shrink-0 text-fg-faint" />
          </button>
        </MenuTrigger>
        <MenuContent className="w-64">
          {workspaces.map((workspace) => (
            <MenuItem
              key={workspace.id}
              onSelect={() => {
                if (workspace.id !== info?.id) {
                  select(workspace.id);
                  navigate("/");
                }
              }}
            >
              <Initial name={workspace.name} className="size-4 text-[10px]" />
              <span className="min-w-0 flex-1 truncate">{workspace.name}</span>
              <span className="text-[11px] text-fg-faint">
                {workspace.personal ? t("Personal") : roleLabel[workspace.role]}
              </span>
              {workspace.id === info?.id && <Check className="size-3.5 shrink-0" />}
            </MenuItem>
          ))}
          <MenuSeparator />
          {info && (
            <MenuItem
              icon={info.personal ? Settings : Users}
              onSelect={() => setDialog("settings")}
            >
              {info.personal ? t("About this workspace") : t("Members and settings")}
            </MenuItem>
          )}
          {info && (
            <MenuItem icon={CalendarClock} onSelect={() => setDialog("reviews")}>
              {t("Pages to review")}
            </MenuItem>
          )}
          {info && canWrite && (
            <MenuItem icon={Eraser} onSelect={() => setDialog("cleanup")}>
              {t("Clean up the workspace…")}
            </MenuItem>
          )}
          {info && canWrite && (
            <MenuItem icon={Import} onSelect={() => setDialog("import")}>
              {t("Import notes…")}
            </MenuItem>
          )}
          {info && canWrite && (
            <MenuItem icon={FileSpreadsheet} onSelect={() => setDialog("csv")}>
              {t("Import a CSV file…")}
            </MenuItem>
          )}
          {info?.role === "owner" && (
            <MenuItem icon={Download} onSelect={() => setDialog("export")}>
              {t("Export as Markdown…")}
            </MenuItem>
          )}
          {info?.role === "owner" && (
            <MenuItem icon={FileCode} onSelect={() => setDialog("html")}>
              {t("Export as HTML…")}
            </MenuItem>
          )}
          {info?.role === "owner" && (
            <MenuItem icon={Package} onSelect={() => setDialog("archive")}>
              {t("Export as a Trameo archive…")}
            </MenuItem>
          )}
          <MenuItem icon={Plus} onSelect={() => setDialog("create")}>
            {t("New shared workspace")}
          </MenuItem>
          <MenuItem icon={PackageOpen} onSelect={() => setDialog("restore")}>
            {t("Import a Trameo workspace…")}
          </MenuItem>
        </MenuContent>
      </Menu>
      {info?.role === "owner" && (
        <ExportDialog
          workspaceId={info.id}
          workspaceName={info.name}
          open={dialog === "export"}
          onOpenChange={(open) => setDialog(open ? "export" : null)}
        />
      )}
      {info?.role === "owner" && (
        <ExportDialog
          workspaceId={info.id}
          workspaceName={info.name}
          format="html"
          open={dialog === "html"}
          onOpenChange={(open) => setDialog(open ? "html" : null)}
        />
      )}
      {info?.role === "owner" && (
        <ExportDialog
          workspaceId={info.id}
          workspaceName={info.name}
          format="trameo"
          open={dialog === "archive"}
          onOpenChange={(open) => setDialog(open ? "archive" : null)}
        />
      )}
      <WorkspaceImportDialog
        open={dialog === "restore"}
        onOpenChange={(open) => setDialog(open ? "restore" : null)}
      />
      {info && (
        <ImportDialog
          workspaceId={info.id}
          open={dialog === "import"}
          onOpenChange={(open) => setDialog(open ? "import" : null)}
        />
      )}
      {info && dialog === "csv" && <CsvImportDialog onClose={() => setDialog(null)} />}
      {info && dialog === "cleanup" && (
        <CleanupDialog open onOpenChange={(open) => setDialog(open ? "cleanup" : null)} />
      )}
      {info && dialog === "reviews" && (
        <ReviewsDialog open onOpenChange={(open) => setDialog(open ? "reviews" : null)} />
      )}
      <CreateWorkspaceDialog
        open={dialog === "create"}
        onOpenChange={(open) => setDialog(open ? "create" : null)}
      />
      {info && dialog === "settings" && (
        <WorkspaceDialog
          key={info.id}
          workspace={info}
          open
          target={target}
          onOpenChange={(open) => {
            setDialog(open ? "settings" : null);
            if (!open) setTarget(undefined);
          }}
        />
      )}
    </>
  );
}

/** Signed-in account: profile, administration, about, sign-out. */
function AccountMenu() {
  const user = useUser();
  const { logout } = useSession();
  // A link from the application (#352) may ask for a window of settings.
  const [asked] = useState(takeSettingsLink);
  const [dialog, setDialog] = useState<"account" | "admin" | "about" | null>(
    asked?.dialog === "admin" && !user.is_admin ? null : (asked?.dialog ?? null),
  );
  return (
    <>
      {user.is_admin && <BackupWarning onOpen={() => setDialog("admin")} />}
      <Menu>
        <MenuTrigger asChild>
          <button
            type="button"
            aria-label={t("Account: {{name}}", { name: user.name })}
            className="flex h-8 w-full items-center gap-2 rounded-md px-2 text-left text-[13px] text-fg-muted transition-colors hover:bg-bg-hover hover:text-fg"
          >
            <span
              aria-hidden
              className="grid size-5 shrink-0 place-items-center rounded-full bg-bg-active text-[11px] font-semibold text-fg"
            >
              {user.name.trim().charAt(0).toUpperCase()}
            </span>
            <span className="truncate">{user.name}</span>
          </button>
        </MenuTrigger>
        <MenuContent side="top" className="w-60">
          <div className="px-2 py-1.5">
            <p className="truncate font-medium">{user.name}</p>
            <p className="truncate text-[12px] text-fg-faint">{user.email}</p>
          </div>
          <MenuSeparator />
          <MenuItem icon={UserRound} onSelect={() => setDialog("account")}>
            {t("My account")}
          </MenuItem>
          {user.is_admin && (
            <MenuItem icon={ShieldCheck} onSelect={() => setDialog("admin")}>
              {t("Administration")}
            </MenuItem>
          )}
          <MenuItem icon={Info} onSelect={() => setDialog("about")}>
            {t("About Trameo")}
          </MenuItem>
          <MenuSeparator />
          <MenuItem icon={LogOut} onSelect={() => void logout()}>
            {t("Sign out")}
          </MenuItem>
        </MenuContent>
      </Menu>
      {dialog === "account" && (
        <AccountDialog
          open
          onOpenChange={(open) => setDialog(open ? "account" : null)}
          initialTab={asked?.dialog === "account" ? asked.tab : undefined}
        />
      )}
      {dialog === "admin" &&
        (native ? (
          <AdminInBrowserDialog open onOpenChange={(open) => setDialog(open ? "admin" : null)} />
        ) : (
          <AdminDialog
            open
            onOpenChange={(open) => setDialog(open ? "admin" : null)}
            initialTab={asked?.dialog === "admin" ? asked.tab : undefined}
          />
        ))}
      {dialog === "about" && (
        <AboutDialog open onOpenChange={(open) => setDialog(open ? "about" : null)} />
      )}
    </>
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
  onClick?: (() => void) | undefined;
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
