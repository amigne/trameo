/** Workspace windows: creation, settings and members. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Button,
  Dialog,
  Field,
  FormError,
  Input,
  Select,
  SettingsDialog,
  type SettingsTab,
} from "@trameo/ui";
import { PAGE_WIDTHS, type PageWidth } from "@trameo/workspace";
import { LogOut, Settings2, Sparkles, Trash2, UserMinus, UsersRound, Workflow } from "lucide-react";
import { type FormEvent, useState } from "react";
import { AiWorkspaceSection } from "./ai-settings.tsx";
import { answered, api } from "./api.ts";
import { AutomationsSection } from "./automations.tsx";
import { deletedWorkspacesKey } from "./DeletedWorkspaces.tsx";
import { t } from "./i18n.ts";
import { navigate } from "./navigation.ts";
import { widthLabel } from "./page-width.tsx";
import { errorMessage, useUser } from "./session.tsx";
import {
  OFFERED_ROLES,
  type Role,
  roleLabel,
  useRefreshWorkspaces,
  useWorkspace,
  type WorkspaceInfo,
} from "./workspace.tsx";

const roleHint: Record<Role, string> = {
  get owner() {
    return t("changes everything and manages members");
  },
  get editor() {
    return t("creates and changes pages");
  },
  get commenter() {
    return t("reads and comments on pages");
  },
  get viewer() {
    return t("reads pages");
  },
};

/** Roles a member's picker lists: the offered ones, plus the member's own if no longer offered. */
function rolesFor(current: Role): Role[] {
  return OFFERED_ROLES.includes(current) ? OFFERED_ROLES : [...OFFERED_ROLES, current];
}

export function CreateWorkspaceDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { select } = useWorkspace();
  const refresh = useRefreshWorkspaces();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const { data, error } = await answered(api.POST("/api/v1/workspaces", { body: { name } }));
    if (error || !data) {
      setError(errorMessage(error));
      return;
    }
    await refresh();
    select(data.id);
    navigate("/");
    setName("");
    onOpenChange(false);
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("New shared workspace")}
      description={t("A workspace has its own pages and members. You will own it.")}
    >
      <form className="flex flex-col gap-3" onSubmit={submit}>
        <Field label={t("Workspace name")}>
          {(props) => (
            <Input
              {...props}
              required
              autoFocus
              maxLength={200}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          )}
        </Field>
        <FormError>{error}</FormError>
        <div>
          <Button type="submit" variant="primary">
            {t("Create the workspace")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Where the workspace settings open: a tab, and an automation's run log (#250). */
export interface SettingsTarget {
  tab?: string;
  automationId?: string;
}

const OPEN_SETTINGS = "trameo:workspace-settings";

/** Opens the settings of the current workspace (the sidebar listens). */
export function openWorkspaceSettings(target: SettingsTarget): void {
  window.dispatchEvent(new CustomEvent<SettingsTarget>(OPEN_SETTINGS, { detail: target }));
}

export function onOpenWorkspaceSettings(listener: (target: SettingsTarget) => void): () => void {
  const handler = (event: Event) => listener((event as CustomEvent<SettingsTarget>).detail);
  window.addEventListener(OPEN_SETTINGS, handler);
  return () => window.removeEventListener(OPEN_SETTINGS, handler);
}

export function WorkspaceDialog({
  workspace,
  open,
  onOpenChange,
  target,
}: {
  workspace: WorkspaceInfo;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  target?: SettingsTarget | undefined;
}) {
  const user = useUser();
  const queryClient = useQueryClient();
  const refresh = useRefreshWorkspaces();
  const owner = workspace.role === "owner";
  const membersKey = ["members", workspace.id];
  const members = useQuery({
    queryKey: membersKey,
    enabled: open && !workspace.personal,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/members", {
        params: { path: { workspace_id: workspace.id } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const [name, setName] = useState(workspace.name);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("editor");
  const [error, setError] = useState<string | null>(null);
  const [renameError, setRenameError] = useState<string | null>(null);
  const path = { params: { path: { workspace_id: workspace.id } } };

  const changed = async (result: { error?: unknown }) => {
    setError(result.error ? errorMessage(result.error) : null);
    await queryClient.invalidateQueries({ queryKey: membersKey });
  };

  const rename = async (event: FormEvent) => {
    event.preventDefault();
    const { error } = await answered(
      api.PATCH("/api/v1/workspaces/{workspace_id}", {
        ...path,
        body: { name },
      }),
    );
    setRenameError(error ? errorMessage(error) : null);
    if (!error) await refresh();
  };
  const add = useMutation({
    mutationFn: async () =>
      api.POST("/api/v1/workspaces/{workspace_id}/members", { ...path, body: { email, role } }),
    onSuccess: async (result) => {
      if (!result.error) setEmail("");
      await changed(result);
    },
  });
  const setMemberRole = async (userId: string, next: Role) =>
    changed(
      await answered(
        api.PATCH("/api/v1/workspaces/{workspace_id}/members/{user_id}", {
          params: { path: { workspace_id: workspace.id, user_id: userId } },
          body: { role: next },
        }),
      ),
    );
  const setAutomations = async (userId: string, granted: boolean) =>
    changed(
      await answered(
        api.PUT("/api/v1/workspaces/{workspace_id}/members/{user_id}/automations", {
          params: { path: { workspace_id: workspace.id, user_id: userId } },
          body: { granted },
        }),
      ),
    );
  // A member granted "Manage automations" (#211) manages their own automations.
  const managesAutomations =
    owner || (members.data ?? []).some((m) => m.user_id === user.id && m.manages_automations);
  const remove = async (userId: string) => {
    const result = await answered(
      api.DELETE("/api/v1/workspaces/{workspace_id}/members/{user_id}", {
        params: { path: { workspace_id: workspace.id, user_id: userId } },
      }),
    );
    if (userId === user.id && !result.error) {
      // The workspace was left: back to the personal workspace.
      onOpenChange(false);
      await refresh();
      navigate("/");
      return;
    }
    await changed(result);
  };

  const tabs: SettingsTab[] = [];
  if (owner) {
    tabs.push({
      id: "general",
      label: t("General"),
      icon: <Settings2 />,
      content: (
        <div className="flex flex-col gap-3">
          <form className="flex items-end gap-2" onSubmit={rename}>
            <div className="flex-1">
              <Field label={t("Workspace name")}>
                {(props) => (
                  <Input
                    {...props}
                    required
                    maxLength={200}
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                  />
                )}
              </Field>
            </div>
            <Button type="submit" disabled={name.trim() === workspace.name}>
              {t("Rename")}
            </Button>
          </form>
          <FormError>{renameError}</FormError>
          <HomeSetting workspace={workspace} onChanged={refresh} />
          <PageWidthSetting workspace={workspace} onChanged={refresh} />
          {!workspace.personal && (
            <DeleteWorkspace
              workspace={workspace}
              onDeleted={async () => {
                void queryClient.invalidateQueries({ queryKey: deletedWorkspacesKey });
                onOpenChange(false);
                await refresh();
                navigate("/");
              }}
            />
          )}
        </div>
      ),
    });
  }
  if (!workspace.personal) {
    tabs.push({
      id: "members",
      label: t("Members"),
      icon: <UsersRound />,
      content: (
        <div className="flex flex-col gap-3">
          {owner && (
            <form
              className="flex flex-wrap items-end gap-2"
              onSubmit={(event) => {
                event.preventDefault();
                add.mutate();
              }}
            >
              <div className="min-w-48 flex-1">
                <Field label={t("Add an existing account")}>
                  {(props) => (
                    <Input
                      {...props}
                      type="email"
                      required
                      placeholder={t("address@example.com")}
                      value={email}
                      onChange={(event) => setEmail(event.target.value)}
                    />
                  )}
                </Field>
              </div>
              <Select
                aria-label={t("Role of the new member")}
                className="w-auto"
                value={role}
                onChange={(event) => setRole(event.target.value as Role)}
              >
                {OFFERED_ROLES.map((r) => (
                  <option key={r} value={r}>
                    {roleLabel[r]}
                  </option>
                ))}
              </Select>
              <Button type="submit" variant="primary" disabled={add.isPending}>
                {t("Add")}
              </Button>
            </form>
          )}
          <FormError>{error}</FormError>
          <ul className="flex flex-col divide-y divide-border">
            {(members.data ?? []).map((member) => {
              const self = member.user_id === user.id;
              return (
                <li key={member.user_id} className="flex items-center gap-2 py-1.5">
                  <div className="min-w-0 flex-1">
                    <p className="truncate">
                      {member.name}
                      {self && <span className="text-fg-faint"> {t("(you)")}</span>}
                    </p>
                    <p className="truncate text-[12px] text-fg-faint">{member.email}</p>
                    {owner && member.role === "editor" && (
                      <label className="mt-0.5 flex items-center gap-1.5 text-[12px] text-fg-muted">
                        <input
                          type="checkbox"
                          checked={member.manages_automations ?? false}
                          onChange={(event) =>
                            void setAutomations(member.user_id, event.target.checked)
                          }
                        />
                        {t("Manage automations")}
                      </label>
                    )}
                    {!owner && member.manages_automations && member.role === "editor" && (
                      <p className="text-[12px] text-fg-faint">{t("Manages automations")}</p>
                    )}
                  </div>
                  {owner ? (
                    <Select
                      aria-label={t("Role of {{name}}", { name: member.name })}
                      title={roleHint[member.role]}
                      className="w-auto"
                      value={member.role}
                      onChange={(event) =>
                        setMemberRole(member.user_id, event.target.value as Role)
                      }
                    >
                      {rolesFor(member.role).map((r) => (
                        <option key={r} value={r}>
                          {roleLabel[r]}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    <span className="text-[12px] text-fg-muted">{roleLabel[member.role]}</span>
                  )}
                  {(owner || self) && (
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={
                        self
                          ? t("Leave the workspace")
                          : t("Remove {{name}}", { name: member.name })
                      }
                      title={self ? t("Leave the workspace") : t("Remove from the workspace")}
                      onClick={() => remove(member.user_id)}
                    >
                      {self ? <LogOut className="size-4" /> : <UserMinus className="size-4" />}
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
          <p className="text-[12px] text-fg-faint">
            {t(
              "{{roles}}. To invite someone who has no account, ask the administrator for a link.",
              {
                roles: OFFERED_ROLES.map((r) =>
                  t("{{name}}: {{value}}", { name: roleLabel[r], value: roleHint[r] }),
                ).join(" · "),
              },
            )}
          </p>
        </div>
      ),
    });
  }
  if (owner) {
    tabs.push({
      id: "ai",
      label: t("AI assistant"),
      icon: <Sparkles />,
      content: <AiWorkspaceSection workspaceId={workspace.id} />,
    });
  }
  if (managesAutomations) {
    tabs.push({
      id: "automations",
      label: t("Automations"),
      icon: <Workflow />,
      content: <AutomationsSection workspaceId={workspace.id} openRuns={target?.automationId} />,
    });
  }

  return (
    <SettingsDialog
      open={open}
      onOpenChange={onOpenChange}
      title={workspace.personal ? t("Personal workspace") : t("Workspace settings")}
      description={
        workspace.personal
          ? t(
              "Only you can see your personal workspace. To work with others, create a shared workspace.",
            )
          : t("Your role: {{role}}.", { role: roleLabel[workspace.role] })
      }
      groups={[{ tabs }]}
      {...(target?.tab ? { initialTab: target.tab } : {})}
    />
  );
}

/** The page Home opens (#99): chosen by an owner among the workspace's pages. */
function HomeSetting({
  workspace,
  onChanged,
}: {
  workspace: WorkspaceInfo;
  onChanged: () => Promise<void>;
}) {
  const pages = useQuery({
    queryKey: ["workspace", "home-pages", workspace.id],
    queryFn: async () =>
      (
        (
          await api.GET("/api/v1/workspaces/{workspace_id}/pages", {
            params: { path: { workspace_id: workspace.id } },
          })
        ).data ?? []
      )
        .filter((page) => ["page", "folder", "database"].includes(page.kind) && !page.trashed_at)
        .sort((a, b) => (a.title || "").localeCompare(b.title || "")),
  });
  const [error, setError] = useState<string | null>(null);
  const current = workspace.home_page_id ?? "";
  return (
    <Field
      label={t("Home page")}
      hint={t("The page Home opens for every member. None: the first page of the tree.")}
    >
      {(props) => (
        <>
          <Select
            {...props}
            className="max-w-96"
            value={current}
            onChange={async (event) => {
              const { error } = await answered(
                api.PUT("/api/v1/workspaces/{workspace_id}/home", {
                  params: { path: { workspace_id: workspace.id } },
                  body: { page_id: event.target.value || null },
                }),
              );
              setError(error ? errorMessage(error) : null);
              if (!error) await onChanged();
            }}
          >
            <option value="">{t("None: the first page")}</option>
            {current && !pages.data?.some((page) => page.id === current) && (
              <option value={current}>{t("Untitled")}</option>
            )}
            {pages.data?.map((page) => (
              <option key={page.id} value={page.id}>
                {page.title || t("Untitled")}
              </option>
            ))}
          </Select>
          <FormError>{error}</FormError>
        </>
      )}
    </Field>
  );
}

/** The width of the new pages (#1039), chosen by an owner. */
function PageWidthSetting({
  workspace,
  onChanged,
}: {
  workspace: WorkspaceInfo;
  onChanged: () => Promise<void>;
}) {
  const [error, setError] = useState<string | null>(null);
  return (
    <Field
      label={t("Default page width")}
      hint={t(
        "Given to the pages created from now on, unless their template has a width of its own. The other pages keep theirs.",
      )}
    >
      {(props) => (
        <>
          <Select
            {...props}
            className="max-w-96"
            value={workspace.default_page_width}
            onChange={async (event) => {
              const { error } = await api.PUT("/api/v1/workspaces/{workspace_id}/page-width", {
                params: { path: { workspace_id: workspace.id } },
                body: { width: event.target.value as PageWidth },
              });
              setError(error ? errorMessage(error) : null);
              if (!error) await onChanged();
            }}
          >
            {PAGE_WIDTHS.map((width) => (
              <option key={width} value={width}>
                {widthLabel[width]}
              </option>
            ))}
          </Select>
          <FormError>{error}</FormError>
        </>
      )}
    </Field>
  );
}

/** Deleting a shared workspace (#42): confirmed by typing its name. */
function DeleteWorkspace({
  workspace,
  onDeleted,
}: {
  workspace: WorkspaceInfo;
  onDeleted: () => Promise<void>;
}) {
  const [asked, setAsked] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirmed = typed.trim() === workspace.name;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!confirmed) return;
    setBusy(true);
    const { error } = await answered(
      api.DELETE("/api/v1/workspaces/{workspace_id}", {
        params: { path: { workspace_id: workspace.id } },
      }),
    );
    setBusy(false);
    if (error) {
      setError(errorMessage(error));
      return;
    }
    await onDeleted();
  };

  return (
    <section className="flex flex-col gap-3 border-t border-border pt-4">
      {asked ? (
        <form className="flex flex-col gap-3" onSubmit={submit}>
          <p className="text-[12px] text-fg-muted">
            {t(
              "Every member loses access to “{{name}}” and its pages at once, on all their devices. An administrator can still restore it for a while; after that, it is erased for good.",
              { name: workspace.name },
            )}
          </p>
          <Field label={t("Type the name of the workspace to confirm")}>
            {(props) => (
              <Input
                {...props}
                autoFocus
                autoComplete="off"
                placeholder={workspace.name}
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
              />
            )}
          </Field>
          <FormError>{error}</FormError>
          <div className="flex gap-2">
            <Button
              type="submit"
              variant="primary"
              className="bg-danger hover:bg-danger"
              disabled={!confirmed || busy}
            >
              {t("Delete the workspace")}
            </Button>
            <Button
              variant="ghost"
              onClick={() => {
                setAsked(false);
                setTyped("");
                setError(null);
              }}
            >
              {t("Cancel")}
            </Button>
          </div>
        </form>
      ) : (
        <div>
          <Button className="text-danger" onClick={() => setAsked(true)}>
            <Trash2 className="size-4" />
            {t("Delete the workspace…")}
          </Button>
        </div>
      )}
    </section>
  );
}
