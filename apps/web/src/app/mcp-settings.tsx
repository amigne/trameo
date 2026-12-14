/**
 * MCP servers of the assistant (#217): the administrator declares them for the instance
 * (address and authentication header, never shown again), the owners of a workspace choose
 * those the assistant may use there.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { Button, Field, FormError, Input } from "@trameo/ui";
import { ListChecks, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";

type Server = Schemas["McpServerOut"];
type Tool = Schemas["McpToolOut"];

function ToolList({ tools }: { tools: Tool[] }) {
  if (!tools.length) return <p className="text-[12px] text-fg-faint">{t("No tools.")}</p>;
  return (
    <ul className="flex flex-col gap-1 text-[12px]">
      {tools.map((tool) => (
        <li key={tool.name}>
          <span className="font-medium">{tool.title}</span>
          {" · "}
          <span className="text-fg-faint">
            {tool.read_only ? t("Reads only") : t("Asks for confirmation")}
          </span>
          {tool.description && <p className="text-fg-faint">{tool.description}</p>}
        </li>
      ))}
    </ul>
  );
}

function ServerRow({ server, onChanged }: { server: Server; onChanged: () => void }) {
  const [tools, setTools] = useState<Tool[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const path = { params: { path: { server_id: server.id } } };
  const showTools = async () => {
    if (tools) {
      setTools(null);
      return;
    }
    const { data, error } = await api.GET("/api/v1/admin/ai/mcp-servers/{server_id}/tools", path);
    setError(error ? errorMessage(error) : null);
    setTools(data ?? null);
  };
  const remove = async () => {
    if (!window.confirm(t("Remove the MCP server “{{name}}”?", { name: server.name }))) return;
    await api.DELETE("/api/v1/admin/ai/mcp-servers/{server_id}", path);
    onChanged();
  };
  return (
    <li className="flex flex-col gap-2 py-2">
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{server.name}</p>
          <p className="truncate text-[12px] text-fg-faint">
            {server.url}
            {server.has_secret ? ` · ${server.header}: …${server.hint}` : ""}
          </p>
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Tools of {{name}}", { name: server.name })}
          title={t("Tools")}
          aria-pressed={tools !== null}
          onClick={showTools}
        >
          <ListChecks className="size-4" />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Remove {{name}}", { name: server.name })}
          title={t("Remove")}
          onClick={remove}
        >
          <Trash2 className="size-4" />
        </Button>
      </div>
      {tools && <ToolList tools={tools} />}
      <FormError>{error}</FormError>
    </li>
  );
}

function AddServer({ onAdded }: { onAdded: () => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [header, setHeader] = useState("Authorization");
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState<Tool[] | null>(null);
  if (!open)
    return (
      <div className="flex flex-col gap-2">
        {added && (
          <>
            <p className="text-[12px]">{t("Server added. Its tools:")}</p>
            <ToolList tools={added} />
          </>
        )}
        <Button variant="secondary" className="self-start" onClick={() => setOpen(true)}>
          {t("Add an MCP server")}
        </Button>
      </div>
    );
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    const { data, error } = await api.POST("/api/v1/admin/ai/mcp-servers", {
      body: { name, url, header, secret: secret || null },
    });
    setBusy(false);
    setError(error ? errorMessage(error) : null);
    if (!data) return;
    setAdded(data.tools);
    setOpen(false);
    setName("");
    setUrl("");
    setSecret("");
    onAdded();
  };
  return (
    <form className="flex flex-col gap-3 rounded-md border border-border p-3" onSubmit={submit}>
      <Field label={t("Name")}>
        {(props) => (
          <Input
            {...props}
            required
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </Field>
      <Field
        label={t("Address")}
        hint={t("The URL of the server's MCP endpoint (Streamable HTTP).")}
      >
        {(props) => (
          <Input
            {...props}
            required
            type="url"
            placeholder="https://mcp.example.org/mcp"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
        )}
      </Field>
      <div className="flex gap-2">
        <Field label={t("Header")}>
          {(props) => (
            <Input
              {...props}
              className="w-40"
              value={header}
              onChange={(e) => setHeader(e.target.value)}
            />
          )}
        </Field>
        <div className="flex-1">
          <Field label={t("Value")} hint={t("Optional, for example: Bearer and a token.")}>
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="off"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
              />
            )}
          </Field>
        </div>
      </div>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy}>
          {busy ? t("Connecting…") : t("Add")}
        </Button>
        <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
          {t("Cancel")}
        </Button>
      </div>
    </form>
  );
}

/** Administration: the MCP servers of the instance. */
export function McpAdminSection({ open }: { open: boolean }) {
  const queryClient = useQueryClient();
  const servers = useQuery({
    queryKey: ["admin", "mcp"],
    enabled: open,
    queryFn: async () => (await api.GET("/api/v1/admin/ai/mcp-servers")).data ?? [],
  });
  const changed = () => void queryClient.invalidateQueries({ queryKey: ["admin", "mcp"] });
  return (
    <div className="flex flex-col gap-2">
      <span className="text-[13px] font-medium">{t("MCP servers")}</span>
      <p className="text-[12px] text-fg-faint">
        {t(
          "Their tools (calendar, tickets, home automation…) can be used by the assistant in the workspaces whose owners choose them. A tool that does more than read asks the member for confirmation.",
        )}
      </p>
      {!!servers.data?.length && (
        <ul className="divide-y divide-border">
          {servers.data.map((server) => (
            <ServerRow key={server.id} server={server} onChanged={changed} />
          ))}
        </ul>
      )}
      <AddServer onAdded={changed} />
    </div>
  );
}

/** Workspace settings: the MCP servers the assistant may use here. */
export function McpWorkspaceSection({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const key = ["ai", "mcp", workspaceId];
  const choices = useQuery({
    queryKey: key,
    queryFn: async () =>
      (
        await api.GET("/api/v1/ai/workspaces/{workspace_id}/mcp-servers", {
          params: { path: { workspace_id: workspaceId } },
        })
      ).data ?? [],
  });
  if (!choices.data?.length) return null;
  const toggle = async (id: string, on: boolean) => {
    const enabled = choices.data.filter((s) => s.enabled && s.id !== id).map((s) => s.id);
    const { data } = await api.PUT("/api/v1/ai/workspaces/{workspace_id}/mcp-servers", {
      params: { path: { workspace_id: workspaceId } },
      body: { servers: on ? [...enabled, id] : enabled },
    });
    if (data) queryClient.setQueryData(key, data);
  };
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="text-[13px] font-medium">{t("Tools of MCP servers")}</legend>
      <p className="text-[12px] text-fg-faint">
        {t(
          "The assistant may use the tools of the servers you tick. A tool that does more than read asks for confirmation first.",
        )}
      </p>
      {choices.data.map((server) => (
        <label key={server.id} className="flex items-center gap-2 text-[13px]">
          <input
            type="checkbox"
            checked={server.enabled}
            onChange={(event) => void toggle(server.id, event.target.checked)}
          />
          {server.name}
        </label>
      ))}
    </fieldset>
  );
}
