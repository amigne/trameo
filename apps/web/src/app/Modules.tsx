/**
 * Extension modules (#108, ADR 0050), for the administrators of the instance: install from
 * a package or an address after a security warning, update, enable, limit to some
 * workspaces, remove, and the audit log of these changes.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { Button, Field, FormError, Input } from "@trameo/ui";
import { AlertTriangle, Package, RefreshCw, ShieldAlert, Trash2, Upload } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { answered, api } from "./api.ts";
import { t } from "./i18n.ts";
import { clientModulesKey } from "./modules-changed.tsx";
import { errorMessage } from "./session.tsx";
import { ShownError, shownMessage } from "./shown-error.ts";
import { uploadFile } from "./upload.ts";

type Module = Schemas["ModuleOut"];
type Inspection = Schemas["InspectionOut"];
type ModuleEvent = Schemas["EventOut"];

const modulesKey = ["admin", "modules"] as const;
const eventsKey = ["admin", "modules", "events"] as const;
const workspacesKey = ["admin", "modules", "workspaces"] as const;

const when = (value: string) =>
  dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(value),
  );

function permissionLabel(permission: string): string {
  switch (permission) {
    case "network":
      return t("Network: reach other services");
    case "files":
      return t("Files: read and write attached files");
    case "notifications":
      return t("Notifications: send notifications");
    case "pages":
      return t("Pages: read and change pages");
    case "workspaces":
      return t("Workspaces: reach other workspaces");
    case "secrets":
      return t("Secrets: read stored secrets");
    default:
      return permission;
  }
}

function signatureLabel(signature: string): string {
  switch (signature) {
    case "trusted":
      return t("Signed by a trusted key");
    case "unknown":
      return t("Signed by a key that is not trusted here");
    default:
      return t("Not signed");
  }
}

function statusLabel(status: string): string {
  switch (status) {
    case "ok":
      return t("In service");
    case "restart":
      return t("Starting: Trameo restarts to load it");
    case "disabled":
      return t("Disabled");
    case "safe_mode":
      return t("Not loaded: safe mode");
    case "checksum":
      return t("Not loaded: its package changed since it was installed");
    case "missing":
      return t("Not loaded: its package is missing");
    default:
      return t("Not loaded: its package cannot be read");
  }
}

function actionLabel(action: string): string {
  switch (action) {
    case "install":
      return t("Installed");
    case "update":
      return t("Updated");
    case "enable":
      return t("Enabled");
    case "disable":
      return t("Disabled");
    case "scope":
      return t("Workspaces changed");
    case "remove":
      return t("Removed");
    default:
      return action;
  }
}

function Permissions({
  permissions,
  added,
}: {
  permissions: string[];
  added?: string[] | undefined;
}) {
  if (permissions.length === 0) {
    return <p className="text-fg-muted">{t("It declares no permission.")}</p>;
  }
  return (
    <ul className="list-disc pl-5">
      {permissions.map((permission) => (
        <li key={permission}>
          {permissionLabel(permission)}
          {added?.includes(permission) ? (
            <span className="ml-1 font-medium text-danger">{t("(new)")}</span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

/** What the administrator must read before installing, then the typed confirmation. */
function Review({
  inspection,
  onDone,
  onCancel,
}: {
  inspection: Inspection;
  onDone: () => void;
  onCancel: () => void;
}) {
  const queryClient = useQueryClient();
  const manifest = inspection.manifest;
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const install = useMutation({
    mutationFn: async () => {
      const { error } = await answered(
        api.POST("/api/v1/admin/modules/install", {
          body: { sha256: inspection.sha256, confirm: typed.trim() },
        }),
      );
      if (error) throw new ShownError(errorMessage(error));
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: modulesKey });
      onDone();
    },
    onError: (e) => setError(shownMessage(e, t("An error occurred."))),
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (typed.trim() === manifest.id) install.mutate();
  };
  const update = inspection.installed_version !== null;

  return (
    <form
      className="flex flex-col gap-3 rounded-lg border border-border p-3"
      onSubmit={submit}
      aria-label={t("Review the module")}
    >
      <div>
        <p className="font-medium">
          {manifest.name} <span className="text-fg-muted">{manifest.version}</span>
        </p>
        <p className="text-[12px] text-fg-muted">
          {t("By {{author}} · license {{license}}", {
            author: manifest.author,
            license: manifest.license,
          })}
        </p>
        {manifest.description ? <p className="mt-1">{manifest.description}</p> : null}
        <p className="mt-1 break-all text-[12px] text-fg-faint">
          {t("Source: {{source}}", { source: manifest.source })}
        </p>
        <p className="break-all font-mono text-[11px] text-fg-faint">
          {t("SHA-256: {{sha}}", { sha: inspection.sha256 })}
        </p>
        {update ? (
          <p className="mt-1">
            {t("Updates version {{from}}.", { from: inspection.installed_version ?? "" })}
          </p>
        ) : null}
      </div>

      <div
        role="alert"
        className="flex gap-2 rounded-md border border-danger/40 bg-danger/5 p-2 text-[12px]"
      >
        <ShieldAlert className="mt-0.5 size-4 shrink-0 text-danger" />
        <div className="flex flex-col gap-1">
          <p className="font-medium">
            {t("This module will have full access to this instance's data.")}
          </p>
          <p>
            {t(
              "Its code runs on the server and in every member's browser, with the rights of Trameo: it can read every workspace, the stored secrets and the database, reach the network, and stop Trameo from working. Install only modules from people you trust.",
            )}
          </p>
          {inspection.signature !== "trusted" ? (
            <p className="font-medium text-danger">
              {inspection.signature === "none"
                ? t("This package is not signed: nothing proves who made it.")
                : t("This package is signed by a key this instance does not trust.")}
            </p>
          ) : (
            <p>{signatureLabel(inspection.signature)}</p>
          )}
        </div>
      </div>

      <div className="text-[12px]">
        <p className="font-medium">{t("Permissions it declares")}</p>
        <Permissions
          permissions={manifest.permissions}
          added={update ? inspection.added_permissions : undefined}
        />
        <p className="mt-1 text-fg-faint">
          {t("Shown for information: Trameo does not enforce them yet.")}
        </p>
      </div>

      {inspection.warnings.length ? (
        <div className="text-[12px]">
          <p className="flex items-center gap-1 font-medium">
            <AlertTriangle className="size-3.5 text-danger" />
            {t("It uses parts of Trameo outside the module API")}
          </p>
          <ul className="list-disc break-all pl-5 font-mono text-[11px]">
            {inspection.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}

      <Field label={t("Type “{{id}}” to confirm", { id: manifest.id })}>
        {(props) => (
          <Input
            {...props}
            autoComplete="off"
            placeholder={manifest.id}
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
          disabled={typed.trim() !== manifest.id || install.isPending}
        >
          {update ? t("Update the module") : t("Install the module")}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {t("Cancel")}
        </Button>
      </div>
    </form>
  );
}

function Install({ onInstalled }: { onInstalled: () => void }) {
  const [inspection, setInspection] = useState<Inspection | null>(null);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const fromFile = async (file: File) => {
    setBusy(true);
    setError(null);
    try {
      const sent = await uploadFile(
        "POST",
        "/api/v1/admin/modules/inspect",
        "application/zip",
        file,
        () => undefined,
      );
      const body: unknown = sent.text ? JSON.parse(sent.text) : null;
      if (sent.status >= 400) throw new ShownError(errorMessage(body));
      setInspection(body as Inspection);
    } catch (e) {
      setError(shownMessage(e, t("An error occurred.")));
    } finally {
      setBusy(false);
    }
  };

  const fromUrl = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { data, error } = await answered(
      api.POST("/api/v1/admin/modules/inspect-url", {
        body: { url: url.trim() },
      }),
    );
    setBusy(false);
    if (error) setError(errorMessage(error));
    else if (data) setInspection(data);
  };

  if (inspection) {
    return (
      <Review
        inspection={inspection}
        onCancel={() => setInspection(null)}
        onDone={() => {
          setInspection(null);
          setUrl("");
          onInstalled();
        }}
      />
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <input
          ref={input}
          type="file"
          accept=".zip,application/zip"
          className="hidden"
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void fromFile(file);
          }}
        />
        <Button size="sm" disabled={busy} onClick={() => input.current?.click()}>
          <Upload className="size-3.5" />
          {t("Install from a package…")}
        </Button>
      </div>
      <form className="flex items-end gap-2" onSubmit={fromUrl}>
        <div className="flex-1">
          <Field label={t("Or the package's address (https://)")}>
            {(props) => (
              <Input
                {...props}
                type="url"
                placeholder="https://"
                value={url}
                onChange={(event) => setUrl(event.target.value)}
              />
            )}
          </Field>
        </div>
        <Button size="sm" type="submit" disabled={busy || !url.trim().startsWith("https://")}>
          {t("Check the package")}
        </Button>
      </form>
      <FormError>{error}</FormError>
    </div>
  );
}

export function Scope({ module }: { module: Module }) {
  const queryClient = useQueryClient();
  const workspaces = useQuery({
    queryKey: workspacesKey,
    queryFn: async () => (await api.GET("/api/v1/admin/modules/workspaces")).data ?? [],
  });
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: async (ids: string[]) => {
      const { error } = await answered(
        api.PATCH("/api/v1/admin/modules/{module_id}", {
          params: { path: { module_id: module.id } },
          body: { workspace_ids: ids },
        }),
      );
      if (error) throw new ShownError(errorMessage(error));
    },
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: modulesKey }),
        // No restart for a change of workspaces: this page reads its own list again (#355).
        queryClient.invalidateQueries({ queryKey: clientModulesKey }),
      ]),
    onError: (e) => setError(shownMessage(e, t("An error occurred."))),
  });
  const chosen = new Set(module.workspace_ids);
  // The last workspace unticked: an empty list would open the module to every workspace, so
  // nothing is saved before another one is ticked or that is confirmed (#916).
  const [cleared, setCleared] = useState(false);
  const change = (ids: string[]) => {
    setCleared(false);
    save.mutate(ids);
  };
  return (
    <fieldset className="flex flex-col gap-1 text-[12px]">
      <legend className="font-medium">{t("Where it can be used")}</legend>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={chosen.size === 0}
          disabled={save.isPending}
          onChange={(event) => {
            if (event.target.checked) change([]);
          }}
        />
        {t("Every workspace")}
      </label>
      {(workspaces.data ?? []).map((workspace) => (
        <label key={workspace.id} className="flex items-center gap-2 pl-4">
          <input
            type="checkbox"
            checked={!cleared && chosen.has(workspace.id)}
            disabled={save.isPending}
            onChange={(event) => {
              const next = new Set(cleared ? [] : chosen);
              if (event.target.checked) next.add(workspace.id);
              else next.delete(workspace.id);
              if (next.size === 0) setCleared(true);
              else change([...next]);
            }}
          />
          {workspace.name}
        </label>
      ))}
      {cleared && (
        <div role="alert" className="flex flex-wrap items-center gap-2 pt-1">
          <span className="min-w-0 flex-1 basis-60">
            {t(
              "Nothing is saved yet: tick another workspace. Without any, the module can be used in every workspace.",
            )}
          </span>
          <Button size="sm" onClick={() => change([])}>
            {t("Allow every workspace")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setCleared(false)}>
            {t("Cancel")}
          </Button>
        </div>
      )}
      <FormError>{error}</FormError>
    </fieldset>
  );
}

function Remove({ module }: { module: Module }) {
  const queryClient = useQueryClient();
  const [asked, setAsked] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const remove = useMutation({
    mutationFn: async () => {
      const { error } = await answered(
        api.DELETE("/api/v1/admin/modules/{module_id}", {
          params: { path: { module_id: module.id } },
          body: { confirm: typed.trim() },
        }),
      );
      if (error) throw new ShownError(errorMessage(error));
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: modulesKey }),
    onError: (e) => setError(shownMessage(e, t("An error occurred."))),
  });
  if (!asked) {
    return (
      <Button size="sm" variant="ghost" onClick={() => setAsked(true)}>
        <Trash2 className="size-3.5" />
        {t("Remove")}
      </Button>
    );
  }
  return (
    <form
      className="flex flex-col gap-2 text-[12px]"
      onSubmit={(event) => {
        event.preventDefault();
        if (typed.trim() === module.id) remove.mutate();
      }}
    >
      <p className="text-fg-muted">
        {t(
          "Its blocks stay in the pages, shown as unsupported. The automations that use it are suspended.",
        )}
      </p>
      <Field label={t("Type “{{id}}” to confirm", { id: module.id })}>
        {(props) => (
          <Input
            {...props}
            autoFocus
            autoComplete="off"
            placeholder={module.id}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
        )}
      </Field>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button
          type="submit"
          size="sm"
          variant="primary"
          className="bg-danger hover:bg-danger"
          disabled={typed.trim() !== module.id || remove.isPending}
        >
          {t("Remove the module")}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setAsked(false)}>
          {t("Cancel")}
        </Button>
      </div>
    </form>
  );
}

function ModuleItem({ module }: { module: Module }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const toggle = useMutation({
    mutationFn: async (enabled: boolean) => {
      const { error } = await answered(
        api.PATCH("/api/v1/admin/modules/{module_id}", {
          params: { path: { module_id: module.id } },
          body: { enabled },
        }),
      );
      if (error) throw new ShownError(errorMessage(error));
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: modulesKey }),
    onError: (e) => setError(shownMessage(e, t("An error occurred."))),
  });
  const failing = ["checksum", "missing", "unreadable"].includes(module.status);
  return (
    <li className="flex flex-col gap-2 py-3">
      <div className="flex items-start gap-2">
        <Package className="mt-0.5 size-4 shrink-0 text-fg-muted" />
        <div className="min-w-0 flex-1">
          <p className="font-medium">
            {module.name} <span className="text-fg-muted">{module.version}</span>
          </p>
          <p className="text-[12px] text-fg-muted">
            {module.author} · {signatureLabel(module.signature)}
          </p>
          <p className={failing ? "text-[12px] font-medium text-danger" : "text-[12px]"}>
            {statusLabel(module.status)}
          </p>
        </div>
        <label className="flex items-center gap-1 text-[12px]">
          <input
            type="checkbox"
            checked={module.enabled}
            disabled={toggle.isPending}
            onChange={(event) => toggle.mutate(event.target.checked)}
          />
          {t("Enabled")}
        </label>
      </div>
      <div className="pl-6 text-[12px]">
        <Permissions permissions={module.permissions} />
      </div>
      <div className="flex flex-col gap-2 pl-6">
        <Scope module={module} />
        <FormError>{error}</FormError>
        <div>
          <Remove module={module} />
        </div>
      </div>
    </li>
  );
}

function Events({ events }: { events: ModuleEvent[] }) {
  if (events.length === 0) return <p className="text-fg-muted">{t("No change yet.")}</p>;
  return (
    <ul className="flex flex-col divide-y divide-border text-[12px]">
      {events.map((event) => (
        <li key={`${event.at}-${event.module_id}-${event.action}`} className="py-1">
          <span className="font-medium">{actionLabel(event.action)}</span> · {event.module_id}
          {event.version ? ` ${event.version}` : ""} · {event.actor ?? t("someone")} ·{" "}
          {when(event.at)}
          {event.sha256 ? (
            <span className="block break-all font-mono text-[11px] text-fg-faint">
              {event.sha256}
            </span>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

export function ModulesSection({ open }: { open: boolean }) {
  const queryClient = useQueryClient();
  const modules = useQuery({
    queryKey: modulesKey,
    enabled: open,
    refetchOnMount: "always",
    // While Trameo restarts after a change, the list says so; it is read again until done.
    refetchInterval: (query) =>
      query.state.data?.modules.some((m) => m.status === "restart") ? 3000 : false,
    queryFn: async () => (await api.GET("/api/v1/admin/modules")).data ?? null,
  });
  const events = useQuery({
    queryKey: eventsKey,
    enabled: open,
    queryFn: async () => (await api.GET("/api/v1/admin/modules/events")).data ?? [],
  });
  const [installed, setInstalled] = useState(false);
  const list = modules.data?.modules ?? [];

  return (
    <div className="flex flex-col gap-4">
      {modules.data?.safe_mode ? (
        <p role="status" className="rounded-md border border-danger/40 bg-danger/5 p-2">
          {t(
            "Safe mode: Trameo started without any extension module. Remove or disable the module that stopped it, then restart without safe mode.",
          )}
        </p>
      ) : null}
      <p className="text-[12px] text-fg-muted">
        {t(
          "Extension modules add blocks and automations. They run with the full rights of Trameo, on the server and in every member's browser: install only modules from people you trust.",
        )}
      </p>
      <Install
        onInstalled={() => {
          setInstalled(true);
          void queryClient.invalidateQueries({ queryKey: eventsKey });
        }}
      />
      {installed ? (
        <p role="status" className="flex items-center gap-2 text-[12px]">
          <RefreshCw className="size-3.5" />
          {t(
            "Trameo restarts in a few seconds to load the change. Reload the application afterwards to use it.",
          )}
        </p>
      ) : null}
      {list.length ? (
        <ul className="flex flex-col divide-y divide-border">
          {list.map((module) => (
            <ModuleItem key={module.id} module={module} />
          ))}
        </ul>
      ) : (
        <p className="text-fg-muted">{t("No extension module is installed.")}</p>
      )}
      <details>
        <summary className="cursor-pointer font-medium">{t("Audit log")}</summary>
        <div className="mt-2">
          <Events events={events.data ?? []} />
        </div>
      </details>
    </div>
  );
}
