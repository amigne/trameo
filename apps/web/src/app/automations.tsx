/**
 * Automations of a workspace (#251, ADR 0044), for its owner: the list with its actions,
 * the visual editor (a trigger, then actions, if / then / else branches and error
 * handlers), and the log of the runs. Changing them needs the network.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import {
  Button,
  Field,
  FormError,
  Input,
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
  Select,
} from "@trameo/ui";
import {
  ArrowDown,
  ArrowUp,
  Braces,
  ChevronDown,
  ChevronRight,
  Copy,
  GitBranch,
  History,
  MoreHorizontal,
  Pause,
  Pencil,
  Play,
  Plus,
  ShieldAlert,
  Trash2,
  UserCheck,
  Workflow,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { api } from "./api.ts";
import {
  automationState,
  choiceLabel,
  entryDescription,
  entryLabel,
  reasonLabel,
  runState,
  settingHint,
  settingLabel,
  variableLabel,
} from "./automation-labels.ts";
import {
  type ActionStep,
  applies,
  asGroup,
  type Branch,
  type Condition,
  type Config,
  changeList,
  fromGroup,
  type IfStep,
  type LeafCondition,
  type ListPath,
  mixesPlaces,
  moveStep,
  newId,
  removeStep,
  replaceStep,
  type Step,
  variablesFor,
  withoutSecrets,
} from "./automation-model.ts";
import { CopyField } from "./CopyField.tsx";
import { t } from "./i18n.ts";
import { errorMessage, useUser } from "./session.tsx";
import { useWorkspace } from "./workspace.tsx";

type Automation = Schemas["AutomationOut"];
type Catalog = Schemas["AutomationCatalogOut"];
type Entry = Schemas["CatalogEntryOut"];
type Setting = Schemas["SettingOut"];
type Run = Schemas["RunOut"];

const CATALOG_KEY = ["automations", "catalog"] as const;

interface Choices {
  pages: { id: string; title: string; template: boolean }[];
  properties: { id: string; name: string }[];
  members: { id: string; name: string }[];
}

function when(value: string): string {
  return dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(value),
  );
}

function useCatalog() {
  return useQuery({
    queryKey: CATALOG_KEY,
    staleTime: 5 * 60_000,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/automations/catalog");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
}

function useChoices(workspaceId: string): Choices {
  const { info, tree, properties } = useWorkspace();
  const members = useQuery({
    queryKey: ["members", workspaceId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/members", {
        params: { path: { workspace_id: workspaceId } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const here = info?.id === workspaceId;
  return {
    pages: here
      ? [...tree.pages.values()]
          .filter((p) => p.trashedAt === null)
          .map((p) => ({ id: p.id, title: p.title || t("Untitled"), template: p.isTemplate }))
          .sort((a, b) => a.title.localeCompare(b.title))
      : [],
    properties: here ? properties.properties.map((p) => ({ id: p.id, name: p.name })) : [],
    members: (members.data ?? []).map((m) => ({ id: m.user_id, name: m.name || m.email })),
  };
}

type View =
  | { kind: "list" }
  | { kind: "edit"; automation: Automation | null }
  | { kind: "runs"; automation: Automation };

export function AutomationsSection({
  workspaceId,
  openRuns,
}: {
  workspaceId: string;
  /** An automation whose run log opens first (a button's link, #250). */
  openRuns?: string | undefined;
}) {
  const [view, setView] = useState<View>({ kind: "list" });
  const catalog = useCatalog();
  const choices = useChoices(workspaceId);
  const first = useQuery({
    queryKey: ["automations", "one", openRuns],
    enabled: Boolean(openRuns),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/automations/{automation_id}", {
        params: { path: { automation_id: openRuns ?? "" } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const [opened, setOpened] = useState(false);
  useEffect(() => {
    if (first.data && !opened) {
      setOpened(true);
      setView({ kind: "runs", automation: first.data });
    }
  }, [first.data, opened]);
  if (catalog.isError) return <FormError>{t("The automations could not be loaded.")}</FormError>;
  if (!catalog.data) return <p className="text-[13px] text-fg-muted">{t("Loading…")}</p>;
  if (view.kind === "edit")
    return (
      <AutomationEditor
        workspaceId={workspaceId}
        catalog={catalog.data}
        choices={choices}
        automation={view.automation}
        onDone={() => setView({ kind: "list" })}
      />
    );
  if (view.kind === "runs")
    return (
      <RunLog
        automation={view.automation}
        catalog={catalog.data}
        choices={choices}
        onBack={() => setView({ kind: "list" })}
      />
    );
  return (
    <AutomationList
      workspaceId={workspaceId}
      catalog={catalog.data}
      onEdit={(automation) => setView({ kind: "edit", automation })}
      onRuns={(automation) => setView({ kind: "runs", automation })}
    />
  );
}

// --- List ---------------------------------------------------------------------------------

function AutomationList({
  workspaceId,
  catalog,
  onEdit,
  onRuns,
}: {
  workspaceId: string;
  catalog: Catalog;
  onEdit: (automation: Automation | null) => void;
  onRuns: (automation: Automation) => void;
}) {
  const user = useUser();
  const queryClient = useQueryClient();
  const key = ["automations", workspaceId];
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const list = useQuery({
    queryKey: key,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/automations", {
        params: { path: { workspace_id: workspaceId } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const triggers = new Map(catalog.triggers.map((e) => [e.id, e]));

  const act = async (call: () => Promise<{ error?: unknown }>, done?: string) => {
    const result = await call();
    setError(result.error ? errorMessage(result.error) : null);
    setNotice(result.error ? null : (done ?? null));
    await queryClient.invalidateQueries({ queryKey: key });
  };
  const path = (automation: Automation) => ({
    params: { path: { automation_id: automation.id } },
  });

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <p className="flex-1 text-[13px] text-fg-muted">
          {t("Automations do work for you when something happens in the workspace.")}
        </p>
        <Button size="sm" variant="primary" onClick={() => onEdit(null)}>
          <Plus className="size-4" />
          {t("New automation")}
        </Button>
      </div>
      <FormError>{error}</FormError>
      {notice && (
        <p role="status" className="text-[12px] text-fg-muted">
          {notice}
        </p>
      )}
      {list.data && list.data.length === 0 && (
        <p className="rounded-md border border-dashed border-border px-3 py-6 text-center text-[13px] text-fg-muted">
          {t("No automation yet.")}
        </p>
      )}
      <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
        {(list.data ?? []).map((automation) => {
          const trigger = triggers.get(String(automation.trigger.type ?? ""));
          const last = automation.last_run;
          // Another member's automation, for someone who manages only their own (#211).
          const mine = automation.can_manage !== false;
          return (
            <li key={automation.id} className="flex items-start gap-3 px-3 py-2.5">
              <Workflow className="mt-0.5 size-4 shrink-0 text-fg-faint" />
              <div className="min-w-0 flex-1">
                {mine ? (
                  <button
                    type="button"
                    className="truncate text-left text-[13px] font-medium hover:underline"
                    onClick={() => onEdit(automation)}
                  >
                    {automation.name}
                  </button>
                ) : (
                  <p className="truncate text-[13px] font-medium">{automation.name}</p>
                )}
                <p className="text-[12px] text-fg-muted">
                  {trigger
                    ? entryLabel(trigger.id, trigger.label)
                    : String(automation.trigger.type)}
                  {" · "}
                  <span className={automation.state === "active" ? "" : "text-warning"}>
                    {automation.state === "suspended" && automation.suspended_reason
                      ? t("Suspended: {{reason}}", {
                          reason: reasonLabel(automation.suspended_reason),
                        })
                      : automationState(automation.state)}
                  </span>
                </p>
                <p className="text-[12px] text-fg-faint">
                  {last
                    ? t("Last run: {{state}}, {{date}}", {
                        state: runState(last.state),
                        date: when(last.created_at),
                      })
                    : t("Never run")}
                </p>
              </div>
              <Menu>
                <MenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t("Actions on {{name}}", { name: automation.name })}
                  >
                    <MoreHorizontal className="size-4" />
                  </Button>
                </MenuTrigger>
                <MenuContent align="end">
                  {mine && (
                    <MenuItem
                      icon={Play}
                      disabled={automation.state !== "active"}
                      onSelect={() =>
                        act(
                          () =>
                            api.POST("/api/v1/automations/{automation_id}/run", {
                              ...path(automation),
                              body: { data: {} },
                            }),
                          t("“{{name}}” started.", { name: automation.name }),
                        )
                      }
                    >
                      {t("Run now")}
                    </MenuItem>
                  )}
                  {mine && (
                    <MenuItem icon={Pencil} onSelect={() => onEdit(automation)}>
                      {t("Edit")}
                    </MenuItem>
                  )}
                  <MenuItem icon={History} onSelect={() => onRuns(automation)}>
                    {t("Run log")}
                  </MenuItem>
                  {!mine ? null : automation.state === "active" ? (
                    <MenuItem
                      icon={Pause}
                      onSelect={() =>
                        act(() =>
                          api.POST("/api/v1/automations/{automation_id}/pause", path(automation)),
                        )
                      }
                    >
                      {t("Pause")}
                    </MenuItem>
                  ) : (
                    <MenuItem
                      icon={Play}
                      onSelect={() =>
                        act(() =>
                          api.POST("/api/v1/automations/{automation_id}/resume", path(automation)),
                        )
                      }
                    >
                      {t("Resume")}
                    </MenuItem>
                  )}
                  {mine && automation.author_id !== user.id && (
                    <MenuItem
                      icon={UserCheck}
                      onSelect={() =>
                        act(() =>
                          api.POST(
                            "/api/v1/automations/{automation_id}/reassign",
                            path(automation),
                          ),
                        )
                      }
                    >
                      {t("Become its author")}
                    </MenuItem>
                  )}
                  {mine && (
                    <MenuItem
                      icon={Copy}
                      onSelect={() =>
                        act(() =>
                          api.POST("/api/v1/workspaces/{workspace_id}/automations", {
                            params: { path: { workspace_id: workspaceId } },
                            body: {
                              name: t("Copy of {{name}}", { name: automation.name }).slice(0, 200),
                              description: automation.description,
                              trigger: automation.trigger,
                              steps: withoutSecrets(automation.steps as Step[]),
                              offline_mode: automation.offline_mode as "online" | "partial",
                            },
                          }),
                        )
                      }
                    >
                      {t("Duplicate")}
                    </MenuItem>
                  )}
                  {mine && <MenuSeparator />}
                  {mine && (
                    <MenuItem
                      icon={Trash2}
                      danger
                      onSelect={() => {
                        if (
                          window.confirm(
                            t("Delete the automation “{{name}}” and its run log?", {
                              name: automation.name,
                            }),
                          )
                        )
                          void act(() =>
                            api.DELETE("/api/v1/automations/{automation_id}", path(automation)),
                          );
                      }}
                    >
                      {t("Delete")}
                    </MenuItem>
                  )}
                </MenuContent>
              </Menu>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// --- Editor -------------------------------------------------------------------------------

interface EditorContext {
  catalog: Catalog;
  choices: Choices;
  steps: Step[];
  setSteps: (steps: Step[]) => void;
  triggerOutputs: readonly string[];
  actions: Map<string, Entry>;
  conditions: Map<string, Entry>;
}

const HOOK_TRIGGER = "core.webhook_received";
const TIME_TRIGGERS = new Set(["core.schedule", "core.date_reached"]);

/** The secret URL of an automation started by an incoming webhook (#215): made on demand,
 * shown once; a new one replaces it. */
function HookUrl({ automation }: { automation: Automation | null }) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!automation)
    return <p className="text-[12px] text-fg-muted">{t("Save the automation to get its URL.")}</p>;
  const make = async () => {
    setBusy(true);
    const { data, error: failed } = await api.POST("/api/v1/automations/{automation_id}/hook", {
      params: { path: { automation_id: automation.id } },
    });
    setBusy(false);
    setError(failed ? errorMessage(failed) : null);
    if (data) setUrl(data.url);
  };
  const has = automation.has_hook || url !== null;
  return (
    <div className="flex flex-col gap-1.5 rounded-md bg-bg-subtle p-2.5">
      {url ? (
        <>
          <p className="text-[12px] text-fg-muted">
            {t("Give this URL to the other service. It will not be shown again.")}
          </p>
          <CopyField
            value={url}
            label={t("URL of the automation")}
            failedMessage={t("Copy failed: select the link and press Ctrl+C (⌘C).")}
          />
        </>
      ) : (
        <p className="text-[12px] text-fg-muted">
          {has
            ? t("The automation has a URL. A new one replaces it: the current one stops working.")
            : t("The automation has no URL yet.")}
        </p>
      )}
      <div>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={busy}
          onClick={() => void make()}
        >
          {has ? t("New URL") : t("Create the URL")}
        </Button>
      </div>
      {error && <p className="text-[12px] text-danger">{error}</p>}
    </div>
  );
}

function AutomationEditor({
  workspaceId,
  catalog,
  choices,
  automation,
  onDone,
}: {
  workspaceId: string;
  catalog: Catalog;
  choices: Choices;
  automation: Automation | null;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(automation?.name ?? "");
  const [description, setDescription] = useState(automation?.description ?? "");
  const [triggerType, setTriggerType] = useState(
    String(automation?.trigger.type ?? catalog.triggers[0]?.id ?? ""),
  );
  const [triggerConfig, setTriggerConfig] = useState<Config>(
    (automation?.trigger.config as Config | undefined) ?? {},
  );
  const [steps, setSteps] = useState<Step[]>((automation?.steps as Step[] | undefined) ?? []);
  const [offline, setOffline] = useState(automation?.offline_mode ?? "online");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const actions = new Map(catalog.actions.map((e) => [e.id, e]));
  const conditions = new Map(catalog.conditions.map((e) => [e.id, e]));
  const trigger = catalog.triggers.find((e) => e.id === triggerType);
  const context: EditorContext = {
    catalog,
    choices,
    steps,
    setSteps,
    triggerOutputs: trigger?.outputs ?? [],
    actions,
    conditions,
  };
  const mixed = mixesPlaces(steps, (a) => actions.get(a)?.where);

  const save = async () => {
    setSaving(true);
    const body = {
      name: name.trim(),
      description: description.trim(),
      trigger: { type: triggerType, config: triggerConfig },
      steps,
      offline_mode: (mixed ? offline : "online") as "online" | "partial",
    };
    const result = automation
      ? await api.PUT("/api/v1/automations/{automation_id}", {
          params: { path: { automation_id: automation.id } },
          body,
        })
      : await api.POST("/api/v1/workspaces/{workspace_id}/automations", {
          params: { path: { workspace_id: workspaceId } },
          body,
        });
    setSaving(false);
    if (result.error) {
      setError(errorMessage(result.error));
      return;
    }
    await queryClient.invalidateQueries({ queryKey: ["automations", workspaceId] });
    onDone();
  };

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label={t("Name")}>
          {(props) => (
            <Input
              {...props}
              required
              maxLength={200}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          )}
        </Field>
        <Field label={t("Description")}>
          {(props) => (
            <Input
              {...props}
              maxLength={2000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          )}
        </Field>
      </div>

      <section className="flex flex-col gap-2 rounded-md border border-border p-3">
        <h3 className="text-[12px] font-semibold uppercase tracking-wide text-fg-muted">
          {t("When")}
        </h3>
        <Field
          label={t("Trigger")}
          hint={trigger ? entryDescription(trigger.id, trigger.description) : undefined}
        >
          {(props) => (
            <Select
              {...props}
              value={triggerType}
              onChange={(e) => {
                setTriggerType(e.target.value);
                // Time triggers count in the author's zone unless they choose another.
                setTriggerConfig(
                  TIME_TRIGGERS.has(e.target.value)
                    ? { time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone }
                    : {},
                );
              }}
            >
              {catalog.triggers.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entryLabel(entry.id, entry.label)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {trigger && (
          <Settings
            entry={trigger}
            config={triggerConfig}
            onChange={setTriggerConfig}
            variables={[]}
            choices={choices}
          />
        )}
        {triggerType === HOOK_TRIGGER && (
          <HookUrl automation={automation?.trigger.type === HOOK_TRIGGER ? automation : null} />
        )}
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="text-[12px] font-semibold uppercase tracking-wide text-fg-muted">
          {t("Then")}
        </h3>
        <StepList list={steps} path={[]} context={context} />
      </section>

      {mixed && (
        <Field
          label={t("Without a network")}
          hint={t("Some steps need the server; the others can run on the device.")}
        >
          {(props) => (
            <Select {...props} value={offline} onChange={(e) => setOffline(e.target.value)}>
              <option value="online">{t("Wait for the network to run everything")}</option>
              <option value="partial">{t("Run on the device what can run there")}</option>
            </Select>
          )}
        </Field>
      )}

      <FormError>{error}</FormError>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onDone}>
          {t("Cancel")}
        </Button>
        <Button type="submit" variant="primary" disabled={saving || !name.trim()}>
          {t("Save")}
        </Button>
      </div>
    </form>
  );
}

function StepList({
  list,
  path,
  context,
}: {
  list: Step[];
  path: ListPath;
  context: EditorContext;
}) {
  const add = (step: Step) =>
    context.setSteps(changeList(context.steps, path, (items) => [...items, step]));
  return (
    <div className="flex flex-col gap-2">
      {list.map((step, index) => (
        <StepCard
          key={step.id}
          step={step}
          path={path}
          index={index}
          last={index === list.length - 1}
          context={context}
        />
      ))}
      <Menu>
        <MenuTrigger asChild>
          <Button type="button" size="sm" variant="secondary" className="self-start">
            <Plus className="size-4" />
            {t("Add a step")}
          </Button>
        </MenuTrigger>
        <MenuContent className="max-h-80 overflow-y-auto">
          {context.catalog.actions.map((entry) => (
            <MenuItem
              key={entry.id}
              onSelect={() =>
                add({
                  id: newId(context.steps, entry.id),
                  type: "action",
                  action: entry.id,
                  config: {},
                })
              }
            >
              {entryLabel(entry.id, entry.label)}
            </MenuItem>
          ))}
          <MenuSeparator />
          <MenuItem
            icon={GitBranch}
            disabled={context.catalog.conditions.length === 0}
            onSelect={() =>
              add({
                id: newId(context.steps, "if"),
                type: "if",
                condition: { type: context.catalog.conditions[0]?.id ?? "", config: {} },
                then: [],
                else: [],
              })
            }
          >
            {t("Condition (if / then / else)")}
          </MenuItem>
        </MenuContent>
      </Menu>
    </div>
  );
}

function StepCard({
  step,
  path,
  index,
  last,
  context,
}: {
  step: Step;
  path: ListPath;
  index: number;
  last: boolean;
  context: EditorContext;
}) {
  const { steps, setSteps } = context;
  const variables = variablesFor(steps, path, index, {
    trigger: context.triggerOutputs,
    action: (a) => context.actions.get(a)?.outputs ?? [],
  });
  const replace = (next: Step) => setSteps(replaceStep(steps, path, next));
  const entry = step.type === "action" ? context.actions.get(step.action) : undefined;
  const title =
    step.type === "if"
      ? t("If")
      : entry
        ? entryLabel(entry.id, entry.label)
        : t("Unknown action: {{id}}", { id: step.action });
  return (
    <div className="flex flex-col gap-2 rounded-md border border-border bg-bg p-3">
      <div className="flex items-center gap-2">
        {step.type === "if" ? (
          <GitBranch className="size-4 text-fg-faint" />
        ) : (
          <Workflow className="size-4 text-fg-faint" />
        )}
        <span className="text-[13px] font-medium">{title}</span>
        <code className="text-[11px] text-fg-faint">{step.id}</code>
        {entry && (
          <span
            className="rounded bg-bg-hover px-1.5 text-[11px] text-fg-muted"
            title={
              entry.where === "server"
                ? t("This step needs the network.")
                : t("This step can run without a network.")
            }
          >
            {entry.where === "server" ? t("Online only") : t("Offline too")}
          </span>
        )}
        <span className="flex-1" />
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={t("Move up")}
          disabled={index === 0}
          onClick={() => setSteps(moveStep(steps, path, step.id, -1))}
        >
          <ArrowUp className="size-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={t("Move down")}
          disabled={last}
          onClick={() => setSteps(moveStep(steps, path, step.id, 1))}
        >
          <ArrowDown className="size-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={t("Remove the step")}
          onClick={() => setSteps(removeStep(steps, path, step.id))}
        >
          <Trash2 className="size-4" />
        </Button>
      </div>
      {step.type === "action" && entry && (
        <>
          <p className="text-[12px] text-fg-faint">
            {entryDescription(entry.id, entry.description)}
          </p>
          <Settings
            entry={entry}
            config={step.config}
            onChange={(config) => replace({ ...step, config })}
            variables={variables}
            choices={context.choices}
          />
          <Handler step={step} path={path} context={context} />
        </>
      )}
      {step.type === "if" && (
        <IfBody step={step} path={path} context={context} variables={variables} />
      )}
    </div>
  );
}

function Handler({
  step,
  path,
  context,
}: {
  step: ActionStep;
  path: ListPath;
  context: EditorContext;
}) {
  const [open, setOpen] = useState(Boolean(step.catch?.length));
  if (!open)
    return (
      <Button
        type="button"
        size="sm"
        variant="ghost"
        className="self-start"
        onClick={() => setOpen(true)}
      >
        <ShieldAlert className="size-4" />
        {t("Add an error handler")}
      </Button>
    );
  return (
    <Nested label={t("If this step fails")}>
      <StepList list={step.catch ?? []} path={[...path, step.id, "catch"]} context={context} />
    </Nested>
  );
}

function Nested({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2 border-l-2 border-border pl-3">
      <span className="text-[12px] font-semibold text-fg-muted">{label}</span>
      {children}
    </div>
  );
}

function IfBody({
  step,
  path,
  context,
  variables,
}: {
  step: IfStep;
  path: ListPath;
  context: EditorContext;
  variables: string[];
}) {
  const group = asGroup(step.condition);
  const replace = (condition: Condition) =>
    context.setSteps(replaceStep(context.steps, path, { ...step, condition }));
  const branch = (name: Branch) => [...path, step.id, name];
  return (
    <>
      {group ? (
        <div className="flex flex-col gap-2">
          {group.items.length > 1 && (
            <Select
              aria-label={t("Which conditions must hold")}
              className="w-auto self-start"
              value={group.mode}
              onChange={(e) =>
                replace(fromGroup({ ...group, mode: e.target.value as "all" | "any" }))
              }
            >
              <option value="all">{t("All the conditions")}</option>
              <option value="any">{t("Any of the conditions")}</option>
            </Select>
          )}
          {group.items.map((item, i) => (
            <LeafEditor
              // biome-ignore lint/suspicious/noArrayIndexKey: conditions have no id; their place is theirs.
              key={i}
              condition={item}
              context={context}
              variables={variables}
              onChange={(next) =>
                replace(
                  fromGroup({ ...group, items: group.items.map((c, j) => (j === i ? next : c)) }),
                )
              }
              onRemove={
                group.items.length > 1
                  ? () =>
                      replace(fromGroup({ ...group, items: group.items.filter((_, j) => j !== i) }))
                  : undefined
              }
            />
          ))}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="self-start"
            onClick={() =>
              replace(
                fromGroup({
                  ...group,
                  items: [
                    ...group.items,
                    { type: context.catalog.conditions[0]?.id ?? "", config: {} },
                  ],
                }),
              )
            }
          >
            <Plus className="size-4" />
            {t("Add a condition")}
          </Button>
        </div>
      ) : (
        <p className="text-[12px] text-fg-muted">
          {t("This condition was written without the editor; it is kept as it is.")}
        </p>
      )}
      <Nested label={t("Then")}>
        <StepList list={step.then} path={branch("then")} context={context} />
      </Nested>
      <Nested label={t("Otherwise")}>
        <StepList list={step.else} path={branch("else")} context={context} />
      </Nested>
    </>
  );
}

function LeafEditor({
  condition,
  context,
  variables,
  onChange,
  onRemove,
}: {
  condition: LeafCondition;
  context: EditorContext;
  variables: string[];
  onChange: (next: LeafCondition) => void;
  onRemove: (() => void) | undefined;
}) {
  const entry = context.conditions.get(condition.type);
  return (
    <div className="flex flex-col gap-2 rounded-md bg-bg-hover/50 p-2">
      <div className="flex items-center gap-2">
        <Select
          aria-label={t("Condition")}
          className="w-auto"
          value={condition.type}
          onChange={(e) => onChange({ type: e.target.value, config: {} })}
        >
          {context.catalog.conditions.map((c) => (
            <option key={c.id} value={c.id}>
              {entryLabel(c.id, c.label)}
            </option>
          ))}
        </Select>
        <span className="flex-1" />
        {onRemove && (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("Remove the condition")}
            onClick={onRemove}
          >
            <Trash2 className="size-4" />
          </Button>
        )}
      </div>
      {entry && (
        <Settings
          entry={entry}
          config={condition.config ?? {}}
          onChange={(config) => onChange({ ...condition, config })}
          variables={variables}
          choices={context.choices}
        />
      )}
    </div>
  );
}

// --- Settings -----------------------------------------------------------------------------

function Settings({
  entry,
  config,
  onChange,
  variables,
  choices,
}: {
  entry: Entry;
  config: Config;
  onChange: (config: Config) => void;
  variables: string[];
  choices: Choices;
}) {
  if (entry.settings.length === 0) return null;
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      {entry.settings
        .filter((setting) => applies(entry.id, setting.name, config))
        .map((setting) => (
          <SettingInput
            key={setting.name}
            entry={entry.id}
            setting={setting}
            value={config[setting.name]}
            onChange={(value) => {
              const next = { ...config };
              if (value === undefined || value === "") delete next[setting.name];
              else next[setting.name] = value;
              onChange(next);
            }}
            variables={variables}
            choices={choices}
          />
        ))}
    </div>
  );
}

function VariableMenu({ variables, onPick }: { variables: string[]; onPick: (v: string) => void }) {
  if (variables.length === 0) return null;
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={t("Insert a variable")}
          title={t("Insert a variable")}
        >
          <Braces className="size-4" />
        </Button>
      </MenuTrigger>
      <MenuContent align="end" className="max-h-72 overflow-y-auto">
        {variables.map((name) => (
          <MenuItem key={name} onSelect={() => onPick(`{{${name}}}`)}>
            <span className="flex flex-col">
              <span>{variableLabel(name)}</span>
              {variableLabel(name) !== name && (
                <code className="text-[11px] text-fg-faint">{`{{${name}}}`}</code>
              )}
            </span>
          </MenuItem>
        ))}
      </MenuContent>
    </Menu>
  );
}

const LONG_TEXT = new Set(["message", "markdown", "headers", "body", "prompt"]);

function SettingInput({
  entry,
  setting,
  value,
  onChange,
  variables,
  choices,
}: {
  entry: string;
  setting: Setting;
  value: unknown;
  onChange: (value: unknown) => void;
  variables: string[];
  choices: Choices;
}) {
  const label = settingLabel(entry, setting.name, setting.label) + (setting.required ? " *" : "");
  const text = typeof value === "string" ? value : value == null ? "" : JSON.stringify(value);
  type FieldProps = { id: string; "aria-describedby"?: string; "aria-invalid"?: true };
  const hint = settingHint(entry, setting.name);
  const withVariables = (input: (props: FieldProps) => ReactNode, wide = false) => (
    <div className={wide ? "sm:col-span-2" : undefined}>
      <Field label={label} hint={hint}>
        {(props) => (
          <div className="flex items-start gap-1">
            <div className="min-w-0 flex-1">{input(props)}</div>
            <VariableMenu variables={variables} onPick={(v) => onChange(text + v)} />
          </div>
        )}
      </Field>
    </div>
  );

  if (setting.secret && value && typeof value === "object")
    return (
      <Field label={label} hint={t("Kept. Type a new value to replace it.")}>
        {(props) => <Input {...props} type="password" onChange={(e) => onChange(e.target.value)} />}
      </Field>
    );
  if (TIME_TRIGGERS.has(entry) && setting.name === "time")
    return (
      <Field label={label} hint={hint}>
        {(props) => (
          <Input
            {...props}
            type="time"
            value={text}
            onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value)}
          />
        )}
      </Field>
    );
  if (setting.secret)
    return (
      <Field label={label} hint={hint}>
        {(props) => (
          <Input
            {...props}
            type="password"
            autoComplete="off"
            value={text}
            onChange={(e) => onChange(e.target.value)}
          />
        )}
      </Field>
    );

  switch (setting.kind) {
    case "boolean":
      return (
        <label className="flex items-center gap-2 self-end text-[13px]">
          <input
            type="checkbox"
            checked={value === true}
            onChange={(e) => onChange(e.target.checked ? true : undefined)}
          />
          {label}
        </label>
      );
    case "choice":
      return (
        <Field label={label} hint={hint}>
          {(props) => (
            <Select {...props} value={text} onChange={(e) => onChange(e.target.value)}>
              <option value="">{setting.required ? t("Choose…") : t("Default")}</option>
              {setting.choices.map((c) => (
                <option key={c} value={c}>
                  {choiceLabel(entry, c)}
                </option>
              ))}
            </Select>
          )}
        </Field>
      );
    case "number":
      return (
        <Field label={label} hint={hint}>
          {(props) => (
            <Input
              {...props}
              type="number"
              value={text}
              onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))}
            />
          )}
        </Field>
      );
    case "members":
      return <MembersInput label={label} value={value} onChange={onChange} choices={choices} />;
    case "property":
      return (
        <Field label={label}>
          {(props) =>
            choices.properties.length > 0 ? (
              <Select {...props} value={text} onChange={(e) => onChange(e.target.value)}>
                <option value="">{t("Choose…")}</option>
                {choices.properties.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            ) : (
              <Input {...props} value={text} onChange={(e) => onChange(e.target.value)} />
            )
          }
        </Field>
      );
    case "page":
      return (
        <PageInput
          label={label}
          value={text}
          onChange={onChange}
          variables={variables}
          choices={choices}
        />
      );
  }
  if (entry === "core.set_properties" && setting.name === "values")
    return <ValuesInput label={label} value={value} onChange={onChange} choices={choices} />;
  if (LONG_TEXT.has(setting.name))
    return withVariables(
      (props) => (
        <textarea
          {...props}
          className="min-h-20 w-full rounded-md border border-border bg-bg px-2.5 py-1.5 text-[13px]"
          value={text}
          onChange={(e) => onChange(e.target.value)}
        />
      ),
      true,
    );
  return withVariables((props) => (
    <Input {...props} value={text} onChange={(e) => onChange(e.target.value)} />
  ));
}

function PageInput({
  label,
  value,
  onChange,
  variables,
  choices,
}: {
  label: string;
  value: string;
  onChange: (value: unknown) => void;
  variables: string[];
  choices: Choices;
}) {
  const known = choices.pages.some((p) => p.id === value);
  const variable = value !== "" && !known;
  return (
    <Field label={label}>
      {(props) => (
        <div className="flex items-start gap-1">
          {variable || choices.pages.length === 0 ? (
            <Input {...props} value={value} onChange={(e) => onChange(e.target.value)} />
          ) : (
            <Select {...props} value={value} onChange={(e) => onChange(e.target.value)}>
              <option value="">{t("None")}</option>
              {choices.pages.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.template ? t("{{title}} (template)", { title: p.title }) : p.title}
                </option>
              ))}
            </Select>
          )}
          <VariableMenu variables={variables} onPick={(v) => onChange(v)} />
        </div>
      )}
    </Field>
  );
}

function MembersInput({
  label,
  value,
  onChange,
  choices,
}: {
  label: string;
  value: unknown;
  onChange: (value: unknown) => void;
  choices: Choices;
}) {
  const chosen = new Set(Array.isArray(value) ? value.map(String) : []);
  const toggle = (id: string, on: boolean) => {
    const next = new Set(chosen);
    if (on) next.add(id);
    else next.delete(id);
    onChange(next.size > 0 ? [...next] : undefined);
  };
  const options = [
    { id: "author", name: t("The author of the automation") },
    { id: "trigger", name: t("The person who started it") },
    ...choices.members,
  ];
  return (
    <fieldset className="flex flex-col gap-1 sm:col-span-2">
      <legend className="text-[12px] font-medium text-fg-muted">{label}</legend>
      <div className="flex max-h-32 flex-wrap gap-x-4 gap-y-1 overflow-y-auto">
        {options.map((o) => (
          <label key={o.id} className="flex items-center gap-1.5 text-[13px]">
            <input
              type="checkbox"
              checked={chosen.has(o.id)}
              onChange={(e) => toggle(o.id, e.target.checked)}
            />
            {o.name}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function ValuesInput({
  label,
  value,
  onChange,
  choices,
}: {
  label: string;
  value: unknown;
  onChange: (value: unknown) => void;
  choices: Choices;
}) {
  const rows = Object.entries(
    value && typeof value === "object" && !Array.isArray(value) ? (value as Config) : {},
  );
  const write = (next: [string, unknown][]) =>
    onChange(next.length > 0 ? Object.fromEntries(next) : undefined);
  const name = (key: string) => choices.properties.find((p) => p.id === key)?.name ?? key;
  const unused = choices.properties.filter((p) => !rows.some(([k]) => k === p.id));
  return (
    <fieldset className="flex flex-col gap-1 sm:col-span-2">
      <legend className="text-[12px] font-medium text-fg-muted">{label}</legend>
      {rows.map(([key, v]) => (
        <div key={key} className="flex items-center gap-2">
          <span className="w-32 truncate text-[13px]">{name(key)}</span>
          <Input
            aria-label={t("Value of {{name}}", { name: name(key) })}
            value={v == null ? "" : String(v)}
            placeholder={t("Empty")}
            onChange={(e) => write(rows.map(([k, old]) => [k, k === key ? e.target.value : old]))}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("Remove {{name}}", { name: name(key) })}
            onClick={() => write(rows.filter(([k]) => k !== key))}
          >
            <Trash2 className="size-4" />
          </Button>
        </div>
      ))}
      {unused.length > 0 && (
        <Select
          aria-label={t("Add a property")}
          className="w-auto self-start"
          value=""
          onChange={(e) => e.target.value && write([...rows, [e.target.value, ""]])}
        >
          <option value="">{t("Add a property…")}</option>
          {unused.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      )}
    </fieldset>
  );
}

// --- Run log ------------------------------------------------------------------------------

function RunLog({
  automation,
  catalog,
  choices,
  onBack,
}: {
  automation: Automation;
  catalog: Catalog;
  choices: Choices;
  onBack: () => void;
}) {
  const runs = useQuery({
    queryKey: ["automations", "runs", automation.id],
    refetchInterval: 10_000,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/automations/{automation_id}/runs", {
        params: { path: { automation_id: automation.id }, query: { limit: 50 } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const person = (id: string | null | undefined) =>
    id ? (choices.members.find((m) => m.id === id)?.name ?? t("Former member")) : null;
  const trigger = catalog.triggers.find((e) => e.id === automation.trigger.type);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center gap-2">
        <Button size="sm" variant="ghost" onClick={onBack}>
          {t("Back")}
        </Button>
        <h3 className="flex-1 truncate text-[13px] font-medium">
          {t("Run log of “{{name}}”", { name: automation.name })}
        </h3>
      </div>
      {runs.data && runs.data.length === 0 && (
        <p className="text-[13px] text-fg-muted">{t("It has not run yet.")}</p>
      )}
      <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
        {(runs.data ?? []).map((run) => (
          <RunRow
            key={run.id}
            run={run}
            steps={automation.steps as Step[]}
            catalog={catalog}
            triggerLabel={trigger ? entryLabel(trigger.id, trigger.label) : run.trigger_type}
            person={person(run.triggered_by)}
          />
        ))}
      </ul>
    </div>
  );
}

function RunRow({
  run,
  steps,
  catalog,
  triggerLabel,
  person,
}: {
  run: Run;
  steps: Step[];
  catalog: Catalog;
  triggerLabel: string;
  person: string | null;
}) {
  const [open, setOpen] = useState(false);
  const failed = run.state === "failed" || run.state === "stopped" || run.state === "refused";
  const actions = new Map(catalog.actions.map((e) => [e.id, e]));
  const byId = new Map(
    (function walk(list: Step[]): [string, Step][] {
      return list.flatMap((s) => [
        [s.id, s] as [string, Step],
        ...(s.type === "if" ? [...walk(s.then), ...walk(s.else)] : walk(s.catch ?? [])),
      ]);
    })(steps),
  );
  const stepName = (id: string) => {
    const step = byId.get(id);
    if (!step) return id;
    if (step.type === "if") return t("Condition {{id}}", { id });
    const entry = actions.get(step.action);
    return entry ? entryLabel(entry.id, entry.label) : step.action;
  };
  const summary = [
    triggerLabel,
    person ? t("by {{name}}", { name: person }) : null,
    run.device ? t("on {{device}}", { device: run.device }) : null,
    t("{{ms}} ms", { ms: run.spent_ms }),
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="px-3 py-2">
      <button
        type="button"
        aria-expanded={open}
        className="flex w-full items-start gap-2 text-left"
        onClick={() => setOpen(!open)}
      >
        {open ? (
          <ChevronDown className="mt-0.5 size-4 shrink-0 text-fg-faint" />
        ) : (
          <ChevronRight className="mt-0.5 size-4 shrink-0 text-fg-faint" />
        )}
        <span className="min-w-0 flex-1">
          <span className={`text-[13px] font-medium ${failed ? "text-danger" : ""}`}>
            {runState(run.state)}
          </span>
          <span className="text-[12px] text-fg-muted"> · {when(run.created_at)}</span>
          <span className="block text-[12px] text-fg-faint">{summary}</span>
          {(run.error || run.reason) && (
            <span className="block text-[12px] text-danger">
              {run.error ?? reasonLabel(run.reason ?? "")}
            </span>
          )}
        </span>
      </button>
      {open && (
        <ol className="mt-2 ml-6 flex flex-col gap-1 border-l border-border pl-3">
          {run.log.length === 0 && (
            <li className="text-[12px] text-fg-muted">{t("No step ran.")}</li>
          )}
          {(run.log as Record<string, unknown>[]).map((entry, i) => {
            const result = entry.result;
            const outcome =
              entry.type === "if"
                ? result === true
                  ? t("true: “Then” branch")
                  : result === false
                    ? t("false: “Otherwise” branch")
                    : t("error")
                : result === "ok"
                  ? t("done")
                  : t("failed");
            return (
              // biome-ignore lint/suspicious/noArrayIndexKey: the log is a fixed list in order.
              <li key={i} className="text-[12px]">
                <span className="font-medium">{stepName(String(entry.step))}</span>
                <span className="text-fg-muted">
                  {" "}
                  — {outcome}
                  {typeof entry.attempt === "number" && entry.attempt > 1
                    ? ` (${t("attempt {{n}}", { n: entry.attempt })})`
                    : ""}
                  {typeof entry.ms === "number" ? ` · ${t("{{ms}} ms", { ms: entry.ms })}` : ""}
                  {typeof entry.status === "number" ? ` · HTTP ${entry.status}` : ""}
                </span>
                {typeof entry.error === "string" && (
                  <span className="block text-danger">{entry.error}</span>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </li>
  );
}
