/**
 * AI settings (ADR 0032): keys at three levels (personal in My account, workspace in the
 * workspace settings, global in Administration), the instance settings and the switch of
 * a workspace. A key is never shown again once saved: only its last four characters.
 * Semantic search (ADR 0033): the embedding model, on a global key, and the index's state.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { currentFormats, formatNumber, useFormats } from "@trameo/i18n";
import { Button, Field, FormError, Input, Select } from "@trameo/ui";
import { ArrowDown, ArrowUp, BarChart3, RefreshCw, Trash2 } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { formatMoney } from "./ai.tsx";
import { api } from "./api.ts";
import { t, useAppT } from "./i18n.ts";
import { McpAdminSection, McpWorkspaceSection } from "./mcp-settings.tsx";
import { editedNumber, parseTyped } from "./number-text.ts";
import { errorMessage, useSession, useUser } from "./session.tsx";
import { type Role, roleLabel } from "./workspace.tsx";

type Key = Schemas["KeyOut"];
type Level = Key["level"];
type Provider = Key["provider"];
type Settings = Schemas["SettingsOut"];

const ROLES: Role[] = ["owner", "editor", "commenter", "viewer"];
const PROVIDERS: Provider[] = [
  "anthropic",
  "openai",
  "gemini",
  "mistral",
  "deepseek",
  "voyage",
  "custom",
];
// Providers that only embed texts (semantic search): instance keys only.
const EMBEDDING_ONLY: Provider[] = ["voyage"];

export function useAiMeta() {
  return useQuery({
    queryKey: ["ai", "meta"],
    queryFn: async () => (await api.GET("/api/v1/ai")).data ?? null,
    staleTime: 60_000,
  });
}

function providerLabel(provider: Provider): string {
  return provider === "custom"
    ? t("Self-hosted model")
    : {
        anthropic: "Anthropic (Claude)",
        openai: "OpenAI (ChatGPT)",
        gemini: "Google (Gemini)",
        mistral: "Mistral",
        deepseek: "DeepSeek",
        voyage: "Voyage AI",
      }[provider];
}

function levelName(level: Level): string {
  return level === "personal"
    ? t("Personal keys")
    : level === "workspace"
      ? t("Workspace keys")
      : t("Instance keys");
}

function tokens(value: number): string {
  return formatNumber(value, currentFormats());
}

/** " · CHF 1.20", with the requests of unknown cost (#76). */
function costText(line: { cost?: number; unpriced?: number; requests: number; currency?: string }) {
  const priced = line.requests - (line.unpriced ?? 0);
  if (priced <= 0) return t(" · cost unknown");
  const cost = formatMoney(line.cost ?? 0, line.currency ?? "USD");
  return line.unpriced
    ? t(" · {{cost}} (+ {{count}} requests of unknown cost)", { cost, count: line.unpriced })
    : ` · ${cost}`;
}

function UsageList({ keyId }: { keyId: string }) {
  const usage = useQuery({
    queryKey: ["ai", "usage", keyId],
    queryFn: async () =>
      (await api.GET("/api/v1/ai/keys/{key_id}/usage", { params: { path: { key_id: keyId } } }))
        .data ?? [],
  });
  if (!usage.data) return <p className="text-[12px] text-fg-faint">{t("Loading…")}</p>;
  if (!usage.data.length)
    return <p className="text-[12px] text-fg-faint">{t("Not used in the last 30 days.")}</p>;
  return (
    <ul className="flex flex-col gap-0.5 text-[12px] text-fg-muted">
      {usage.data.map((line) => (
        <li key={line.indexing ? "indexing" : (line.user_id ?? "gone")} className="flex gap-2">
          <span className="min-w-0 flex-1 truncate">
            {line.indexing ? t("Indexing (semantic search)") : (line.name ?? t("Former member"))}
          </span>
          <span className="tabular-nums">
            {t("{{count}} requests · {{input}} + {{output}} tokens", {
              count: line.requests,
              input: tokens(line.input_tokens),
              output: tokens(line.output_tokens),
            })}
            {line.images ? t(" · {{count}} images", { count: line.images }) : null}
            {costText(line)}
          </span>
        </li>
      ))}
    </ul>
  );
}

function RoleChecks({
  roles,
  onChange,
  disabled,
}: {
  roles: Role[];
  onChange: (roles: Role[]) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset className="flex flex-wrap gap-x-3 gap-y-1 text-[12px]" disabled={disabled}>
      <legend className="sr-only">{t("Who may use it")}</legend>
      {ROLES.map((role) => (
        <label key={role} className="flex items-center gap-1">
          <input
            type="checkbox"
            checked={roles.includes(role)}
            onChange={(event) =>
              onChange(event.target.checked ? [...roles, role] : roles.filter((r) => r !== role))
            }
          />
          {roleLabel[role]}
        </label>
      ))}
    </fieldset>
  );
}

type Period = Schemas["QuotaIn"]["period"];

/** A typed number of tokens: whole, so that every separator is one of thousands. */
function tokenCount(text: string): number | null {
  const grouped = /^\d{1,3}(?:[.,' ’\u00a0\u202f]\d{3})+$/.test(text.trim());
  return grouped ? Number(text.replace(/\D/g, "")) : parseTyped(text);
}

/** What each person may use with a key per day, week or month, in tokens and/or money
 * (#76): the first reached blocks; both empty: no limit. */
function QuotaField({
  item,
  onChange,
}: {
  item: Key;
  onChange: (quota: Schemas["QuotaIn"] | null) => void;
}) {
  const currency = useAiMeta().data?.currency ?? "USD";
  const [tokenDraft, setTokenDraft] = useState<string | null>(null);
  const [amountDraft, setAmountDraft] = useState<string | null>(null);
  const period: Period = item.quota?.period ?? "month";
  const tokenText = tokenDraft ?? (item.quota?.tokens ? editedNumber(item.quota.tokens) : "");
  const amountText =
    amountDraft ?? (item.quota?.amount != null ? editedNumber(item.quota.amount) : "");
  // A field that was not edited keeps its value: it is not read from its text (#1207).
  const save = (next: Period) => {
    const count = tokenDraft === null ? (item.quota?.tokens ?? null) : tokenCount(tokenDraft);
    const amount = amountDraft === null ? (item.quota?.amount ?? null) : parseTyped(amountDraft);
    if ((count !== null && !(count >= 1)) || (amount !== null && !(amount > 0))) return;
    if (count === null && amount === null) onChange(null);
    else
      onChange({
        tokens: count === null ? null : Math.round(count),
        amount,
        period: next,
      });
  };
  return (
    <div className="flex flex-col gap-1 text-[12px]">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-fg-muted">{t("Quota per person")}</span>
        <div className="w-32">
          <Input
            inputMode="numeric"
            aria-label={t("Tokens per person")}
            placeholder={t("Tokens")}
            className="h-7 text-[12px]"
            value={tokenText}
            onChange={(event) => setTokenDraft(event.target.value)}
            onBlur={() => {
              if (tokenDraft === null) return;
              save(period);
              setTokenDraft(null);
            }}
          />
        </div>
        <div className="w-32">
          <Input
            inputMode="decimal"
            aria-label={t("Amount per person ({{currency}})", { currency })}
            placeholder={currency}
            className="h-7 text-[12px]"
            value={amountText}
            onChange={(event) => setAmountDraft(event.target.value)}
            onBlur={() => {
              if (amountDraft === null) return;
              save(period);
              setAmountDraft(null);
            }}
          />
        </div>
        <div className="w-36">
          <Select
            aria-label={t("Period of the quota")}
            className="h-7 text-[12px]"
            value={period}
            disabled={!item.quota && !tokenDraft?.trim() && !amountDraft?.trim()}
            onChange={(event) => save(event.target.value as Period)}
          >
            <option value="day">{t("per day")}</option>
            <option value="week">{t("per week")}</option>
            <option value="month">{t("per month")}</option>
          </Select>
        </div>
      </div>
      <span className="text-fg-faint">
        {t(
          "In tokens, in {{currency}}, or both: the first one reached blocks. Both empty: no limit. Counted per person, from the start of each day, week (Monday) or month, in UTC. Requests to a model without a price count in tokens only.",
          { currency },
        )}
      </span>
    </div>
  );
}

function KeyRow({ item, onChanged }: { item: Key; onChanged: () => void }) {
  const [showUsage, setShowUsage] = useState(false);
  const [replacing, setReplacing] = useState(false);
  const [secret, setSecret] = useState("");
  const [error, setError] = useState<string | null>(null);
  const path = { params: { path: { key_id: item.id } } };
  const patch = async (body: Schemas["KeyPatch"]) => {
    const { error } = await api.PATCH("/api/v1/ai/keys/{key_id}", { ...path, body });
    setError(error ? errorMessage(error) : null);
    if (!error) onChanged();
    return !error;
  };
  const refresh = async () => {
    const { error } = await api.POST("/api/v1/ai/keys/{key_id}/models", path);
    setError(error ? errorMessage(error) : null);
    if (!error) onChanged();
  };
  const remove = async () => {
    if (!window.confirm(t("Delete the key “{{label}}”?", { label: item.label }))) return;
    await api.DELETE("/api/v1/ai/keys/{key_id}", path);
    onChanged();
  };
  const chat = item.models.filter((m) => m.chat);
  const embeddingOnly = EMBEDDING_ONLY.includes(item.provider);
  return (
    <li className="flex flex-col gap-2 py-2">
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{item.label}</p>
          <p className="truncate text-[12px] text-fg-faint">
            {providerLabel(item.provider)}
            {item.base_url ? ` · ${item.base_url}` : ""}
            {item.hint ? ` · …${item.hint}` : ""}
          </p>
          {!item.editable && item.added_by_name && (
            <p className="truncate text-[12px] text-fg-faint">
              {t("Added by {{name}}", { name: item.added_by_name })}
            </p>
          )}
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Usage")}
          title={t("Usage")}
          aria-pressed={showUsage}
          onClick={() => setShowUsage((v) => !v)}
        >
          <BarChart3 className="size-4" />
        </Button>
        {item.editable && (
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("List the models again")}
            title={t("List the models again")}
            onClick={() => void refresh()}
          >
            <RefreshCw className="size-4" />
          </Button>
        )}
        <Button
          variant="ghost"
          size="icon"
          aria-label={t("Delete the key")}
          title={t("Delete the key")}
          onClick={() => void remove()}
        >
          <Trash2 className="size-4" />
        </Button>
      </div>
      {!item.readable && (
        <p className="text-[12px] text-danger">
          {t("This key can no longer be read: enter it again.")}
        </p>
      )}
      {!item.author_owner && (
        <p className="text-[12px] text-danger">
          {t(
            "The person who added this key is no longer an owner of the workspace: it is not used.",
          )}
        </p>
      )}
      {item.readable && item.author_owner && !item.usable && (
        <p className="text-[12px] text-danger">
          {t("An administrator no longer allows custom URLs here: this key is not used.")}
        </p>
      )}
      <fieldset className="flex flex-col gap-2" disabled={!item.editable}>
        {embeddingOnly ? (
          <p className="text-[12px] text-fg-faint">
            {t("Semantic search only: {{count}} embedding models.", {
              count: item.models.filter((m) => m.embedding).length,
            })}
          </p>
        ) : (
          <div className="flex flex-wrap items-center gap-2 text-[12px]">
            <span className="text-fg-muted">{t("Default model")}</span>
            <Select
              aria-label={t("Default model of {{label}}", { label: item.label })}
              className="h-7 w-auto max-w-64 text-[12px]"
              value={item.default_model ?? ""}
              onChange={(event) => void patch({ default_model: event.target.value || null })}
            >
              <option value="">{t("Automatic")}</option>
              {chat.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </Select>
            <span className="text-fg-faint">{t("{{count}} models", { count: chat.length })}</span>
          </div>
        )}
        {item.level !== "personal" && (
          <div className="flex flex-col gap-1">
            <span className="text-[12px] text-fg-muted">{t("Who may use it")}</span>
            <RoleChecks roles={item.roles} onChange={(roles) => void patch({ roles })} />
          </div>
        )}
        {item.level !== "personal" && (
          <QuotaField item={item} onChange={(quota) => void patch({ quota })} />
        )}
      </fieldset>
      {!item.editable ? null : replacing ? (
        <form
          className="flex items-center gap-2"
          onSubmit={async (event) => {
            event.preventDefault();
            if (await patch({ secret })) {
              setReplacing(false);
              setSecret("");
            }
          }}
        >
          <Input
            type="password"
            autoComplete="off"
            aria-label={t("New API key")}
            placeholder={t("New API key")}
            value={secret}
            onChange={(event) => setSecret(event.target.value)}
          />
          <Button type="submit" size="sm" disabled={!secret.trim()}>
            {t("Replace")}
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setReplacing(false)}>
            {t("Cancel")}
          </Button>
        </form>
      ) : (
        item.has_secret && (
          <div>
            <button
              type="button"
              className="text-[12px] text-accent hover:underline"
              onClick={() => setReplacing(true)}
            >
              {t("Replace the key")}
            </button>
          </div>
        )
      )}
      {showUsage && <UsageList keyId={item.id} />}
      <FormError>{error}</FormError>
    </li>
  );
}

function AddKey({
  level,
  workspaceId,
  onAdded,
}: {
  level: Level;
  workspaceId?: string | undefined;
  onAdded: () => void;
}) {
  const meta = useAiMeta().data;
  const [provider, setProvider] = useState<Provider>("anthropic");
  const [label, setLabel] = useState("");
  const [secret, setSecret] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [roles, setRoles] = useState<Role[]>(["owner", "editor"]);
  const [error, setError] = useState<string | null>(null);
  const customAllowed =
    level === "global" ||
    (level === "workspace" && meta?.owners_custom_urls) ||
    (level === "personal" && meta?.people_custom_urls);
  const offered = PROVIDERS.filter(
    (p) => (p !== "custom" || customAllowed) && (level === "global" || !EMBEDDING_ONLY.includes(p)),
  );
  const custom = provider === "custom";
  const add = useMutation({
    mutationFn: async () => {
      const { error } = await api.POST("/api/v1/ai/keys", {
        body: {
          level,
          workspace_id: workspaceId ?? null,
          provider,
          label,
          secret: secret.trim() || null,
          base_url: custom ? baseUrl.trim() : null,
          model: custom && model.trim() ? model.trim() : null,
          roles: level === "personal" ? null : roles,
        },
      });
      if (error) throw new Error(errorMessage(error));
    },
    onSuccess: () => {
      setLabel("");
      setSecret("");
      setBaseUrl("");
      setModel("");
      setError(null);
      onAdded();
    },
    onError: (e) => setError(e.message),
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    add.mutate();
  };
  return (
    <form className="flex flex-col gap-3 rounded-lg border border-border p-3" onSubmit={submit}>
      <div className="flex flex-wrap gap-2">
        <div className="min-w-40 flex-1">
          <Field label={t("Provider")}>
            {(props) => (
              <Select
                {...props}
                value={provider}
                onChange={(event) => setProvider(event.target.value as Provider)}
              >
                {offered.map((p) => (
                  <option key={p} value={p}>
                    {providerLabel(p)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
        <div className="min-w-40 flex-1">
          <Field label={t("Name")} hint={t("Optional")}>
            {(props) => (
              <Input
                {...props}
                maxLength={100}
                value={label}
                placeholder={providerLabel(provider)}
                onChange={(event) => setLabel(event.target.value)}
              />
            )}
          </Field>
        </div>
      </div>
      {custom && (
        <Field
          label={t("URL of the server")}
          hint={t(
            "An OpenAI-compatible address, such as https://llm.example.com/v1. It must be reachable from the Trameo server.",
          )}
        >
          {(props) => (
            <Input
              {...props}
              type="url"
              required
              value={baseUrl}
              placeholder="https://llm.example.com/v1"
              onChange={(event) => setBaseUrl(event.target.value)}
            />
          )}
        </Field>
      )}
      <Field
        label={t("API key")}
        hint={
          custom
            ? t("Optional for a self-hosted model.")
            : t("Stored encrypted on the server and never shown again.")
        }
      >
        {(props) => (
          <Input
            {...props}
            type="password"
            autoComplete="off"
            required={!custom}
            value={secret}
            onChange={(event) => setSecret(event.target.value)}
          />
        )}
      </Field>
      {custom && (
        <Field
          label={t("Model")}
          hint={t("Optional: used if the server does not list its models.")}
        >
          {(props) => (
            <Input
              {...props}
              maxLength={200}
              value={model}
              placeholder="qwen3:8b"
              onChange={(event) => setModel(event.target.value)}
            />
          )}
        </Field>
      )}
      {level !== "personal" && (
        <div className="flex flex-col gap-1">
          <span className="text-[12px] font-medium text-fg-muted">{t("Who may use it")}</span>
          <RoleChecks roles={roles} onChange={setRoles} />
        </div>
      )}
      <FormError>{error}</FormError>
      <div>
        <Button type="submit" variant="primary" disabled={add.isPending}>
          {add.isPending ? t("Checking the key…") : t("Add the key")}
        </Button>
      </div>
    </form>
  );
}

/** The keys of one level, and the form to add one. */
export function AiKeys({ level, workspaceId }: { level: Level; workspaceId?: string }) {
  useAppT();
  const meta = useAiMeta();
  const queryClient = useQueryClient();
  const queryKey = ["ai", "keys", level, workspaceId ?? null];
  const keys = useQuery({
    queryKey,
    queryFn: async () =>
      (
        await api.GET("/api/v1/ai/keys", {
          params: { query: { level, workspace_id: workspaceId ?? null } },
        })
      ).data ?? [],
  });
  const [adding, setAdding] = useState(false);
  const changed = () => {
    void queryClient.invalidateQueries({ queryKey });
    void queryClient.invalidateQueries({ queryKey: ["ai", "chat"] });
  };
  if (meta.data && !meta.data.available) {
    return (
      <p className="text-fg-muted">
        {t("AI is not set up on this server: an administrator must give it a master key.")}
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      {keys.data?.length ? (
        <ul className="flex flex-col divide-y divide-border">
          {keys.data.map((item) => (
            <KeyRow key={item.id} item={item} onChanged={changed} />
          ))}
        </ul>
      ) : (
        <p className="text-fg-faint">{t("No key yet.")}</p>
      )}
      {adding ? (
        <AddKey
          level={level}
          workspaceId={workspaceId}
          onAdded={() => {
            setAdding(false);
            changed();
          }}
        />
      ) : (
        <div>
          <Button size="sm" onClick={() => setAdding(true)}>
            {t("Add a key")}
          </Button>
        </div>
      )}
    </div>
  );
}

/** My account: my keys, the confirmation preference and my usage. */
export function AiAccountSection() {
  const user = useUser();
  const { refresh } = useSession();
  useFormats();
  const usage = useQuery({
    queryKey: ["ai", "usage", "me"],
    queryFn: async () => (await api.GET("/api/v1/ai/usage")).data ?? [],
  });
  const total = (usage.data ?? []).reduce(
    (sum, line) => ({
      requests: sum.requests + line.requests,
      tokens: sum.tokens + line.input_tokens + line.output_tokens,
      images: sum.images + (line.images ?? 0),
      cost: sum.cost + (line.cost ?? 0),
      unpriced: sum.unpriced + (line.unpriced ?? 0),
      currency: line.currency ?? sum.currency,
    }),
    { requests: 0, tokens: 0, images: 0, cost: 0, unpriced: 0, currency: "USD" },
  );
  return (
    <div className="flex flex-col gap-3">
      <label className="flex items-center gap-2 text-[13px]">
        <input
          type="checkbox"
          checked={user.preferences.ai_confirm}
          onChange={async (event) => {
            await api.PATCH("/api/v1/me", {
              body: { preferences: { ai_confirm: event.target.checked } },
            });
            await refresh();
          }}
        />
        {t("Confirm each request to the assistant, with the pages it sends")}
      </label>
      <p className="text-[12px] text-fg-faint">
        {t("Last 30 days: {{count}} requests, {{tokens}} tokens, whatever the key.", {
          count: total.requests,
          tokens: tokens(total.tokens),
        })}
        {total.images ? ` ${t("{{count}} images generated.", { count: total.images })}` : null}
        {total.requests > total.unpriced
          ? ` ${t("Cost: {{cost}}.", { cost: formatMoney(total.cost, total.currency) })}`
          : null}
      </p>
      <h4 className="text-[13px] font-medium">{levelName("personal")}</h4>
      <p className="text-[12px] text-fg-faint">
        {t("Only you can use them, in every workspace you can read.")}
      </p>
      <AiKeys level="personal" />
    </div>
  );
}

/** Workspace settings (owners): the switch and the workspace keys. */
export function AiWorkspaceSection({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const key = ["ai", "workspace", workspaceId];
  const state = useQuery({
    queryKey: key,
    queryFn: async () =>
      (
        await api.GET("/api/v1/ai/workspaces/{workspace_id}/settings", {
          params: { path: { workspace_id: workspaceId } },
        })
      ).data ?? null,
  });
  const disabled = state.data?.disabled ?? false;
  return (
    <div className="flex flex-col gap-3">
      <label className="flex items-center gap-2 text-[13px]">
        <input
          type="checkbox"
          checked={disabled}
          disabled={!state.data}
          onChange={async (event) => {
            await api.PUT("/api/v1/ai/workspaces/{workspace_id}/settings", {
              params: { path: { workspace_id: workspaceId } },
              body: { disabled: event.target.checked },
            });
            await queryClient.invalidateQueries({ queryKey: key });
            await queryClient.invalidateQueries({ queryKey: ["ai", "chat"] });
          }}
        />
        {t("Turn AI off in this workspace, whatever the key (personal ones too)")}
      </label>
      <p className="text-[12px] text-fg-faint">
        {t(
          "Workspace keys are visible to every owner of the workspace, who may delete them; only the owner who added a key can change it. Members with the roles you choose can use them in this workspace, as long as the person who added the key remains an owner.",
        )}
      </p>
      <AiKeys level="workspace" workspaceId={workspaceId} />
      <GuidelinesSetting workspaceId={workspaceId} />
      <McpWorkspaceSection workspaceId={workspaceId} />
    </div>
  );
}

/** The page that tells AI how the workspace is organised (#499): read by the assistant
 * and by AI tools connected through MCP. */
function GuidelinesSetting({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const key = ["ai", "guidelines", workspaceId];
  const chosen = useQuery({
    queryKey: key,
    queryFn: async () =>
      (
        await api.GET("/api/v1/workspaces/{workspace_id}/ai-guidelines", {
          params: { path: { workspace_id: workspaceId } },
        })
      ).data ?? null,
  });
  const pages = useQuery({
    queryKey: ["ai", "guidelines-pages", workspaceId],
    queryFn: async () =>
      (
        (
          await api.GET("/api/v1/workspaces/{workspace_id}/pages", {
            params: { path: { workspace_id: workspaceId } },
          })
        ).data ?? []
      )
        .filter((page) => page.kind === "page" && !page.trashed_at)
        .sort((a, b) => (a.title || "").localeCompare(b.title || "")),
  });
  const [error, setError] = useState<string | null>(null);
  const current = chosen.data?.page_id ?? "";
  return (
    <section className="flex flex-col gap-2" aria-labelledby="ai-guidelines-title">
      <h3 id="ai-guidelines-title" className="text-[13px] font-semibold">
        {t("AI guidelines")}
      </h3>
      <p className="text-[12px] text-fg-faint">
        {t(
          "A page that tells AI how this workspace is organised: where to file pages, their format, the templates and properties to use. The assistant follows it, and so do AI tools connected through MCP.",
        )}
      </p>
      <Select
        aria-label={t("AI guidelines page")}
        className="h-8 max-w-96 text-[13px]"
        value={current}
        disabled={!chosen.data || !pages.data}
        onChange={async (event) => {
          setError(null);
          const { error: refused } = await api.PUT(
            "/api/v1/workspaces/{workspace_id}/ai-guidelines",
            {
              params: { path: { workspace_id: workspaceId } },
              body: { page_id: event.target.value || null },
            },
          );
          if (refused) setError(errorMessage(refused));
          await queryClient.invalidateQueries({ queryKey: key });
        }}
      >
        <option value="">{t("No guidelines")}</option>
        {current && !pages.data?.some((page) => page.id === current) && (
          <option value={current}>{chosen.data?.title || t("Untitled")}</option>
        )}
        {pages.data?.map((page) => (
          <option key={page.id} value={page.id}>
            {page.title || t("Untitled")}
          </option>
        ))}
      </Select>
      {error && <FormError>{error}</FormError>}
    </section>
  );
}

const LEVEL_LABEL: Record<Level, () => string> = {
  personal: () => t("Personal keys"),
  workspace: () => t("Workspace keys"),
  global: () => t("Instance keys"),
};

/** A change of the settings, or what it is from the last ones saved. */
type Change = Partial<Settings> | ((current: Settings) => Partial<Settings>);

/** Administration: the instance settings and the instance keys. */
export function AiAdminSection({ open }: { open: boolean }) {
  const queryClient = useQueryClient();
  const settings = useQuery({
    queryKey: ["admin", "ai"],
    enabled: open,
    queryFn: async () => (await api.GET("/api/v1/admin/ai/settings")).data ?? null,
  });
  const [error, setError] = useState<string | null>(null);
  const [networks, setNetworks] = useState<string | null>(null);
  const [models, setModels] = useState<Record<string, string> | null>(null);
  const saving = useRef<Promise<void>>(Promise.resolve());
  const data = settings.data;
  if (!data) return <p className="text-fg-faint">{t("Loading…")}</p>;

  const write = async (change: Change) => {
    const current = queryClient.getQueryData<Settings>(["admin", "ai"]) ?? data;
    const next = { ...current, ...(typeof change === "function" ? change(current) : change) };
    const {
      available: _,
      index: __,
      shipped_prices: ___,
      shipped_currency: ____,
      shipped_date: _____,
      ...body
    } = next;
    const { data: saved, error } = await api.PUT("/api/v1/admin/ai/settings", { body });
    setError(error ? errorMessage(error) : null);
    if (saved) queryClient.setQueryData(["admin", "ai"], saved);
    void queryClient.invalidateQueries({ queryKey: ["ai"] });
  };
  // Every setting is sent each time: a change waits for the one before, and starts from its
  // result (#1205).
  const save = (change: Change) => {
    const done = saving.current.then(() => write(change));
    saving.current = done.catch(() => {});
    return done;
  };
  const move = (level: Level, by: number) =>
    void save((current) => {
      const order = current.order.filter((l) => l !== level);
      order.splice(current.order.indexOf(level) + by, 0, level);
      return { order };
    });
  const allowedText = (provider: Provider) =>
    models?.[provider] ?? (data.allowed_models[provider] ?? []).join(", ");

  return (
    <div className="flex flex-col gap-4">
      {!data.available && (
        <p className="rounded-md bg-accent-subtle p-2 text-[12px]">
          {t(
            "No master key: set TRAMEO_SECRETS_KEY in the .env file (trameo generate-secrets-key prints one), then restart Trameo.",
          )}
        </p>
      )}
      <label className="flex items-center gap-2 text-[13px]">
        <input
          type="checkbox"
          checked={data.enabled}
          onChange={(event) => void save({ enabled: event.target.checked })}
        />
        {t("AI is on for this instance")}
      </label>

      <div className="flex flex-col gap-1">
        <span className="text-[13px] font-medium">{t("Order of the keys")}</span>
        <p className="text-[12px] text-fg-faint">
          {t(
            "The first level that has a usable key is used, unless the person picks another. A change is told to everyone who added a key.",
          )}
        </p>
        <ol className="flex flex-col gap-1">
          {data.order.map((level, index) => (
            <li key={level} className="flex items-center gap-2 text-[13px]">
              <span className="w-4 text-fg-faint tabular-nums">{index + 1}.</span>
              <span className="flex-1">{LEVEL_LABEL[level]()}</span>
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("Move up")}
                disabled={index === 0}
                onClick={() => move(level, -1)}
              >
                <ArrowUp className="size-4" />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("Move down")}
                disabled={index === data.order.length - 1}
                onClick={() => move(level, 1)}
              >
                <ArrowDown className="size-4" />
              </Button>
            </li>
          ))}
        </ol>
      </div>

      <div className="flex flex-col gap-1">
        <span className="text-[13px] font-medium">{t("Self-hosted models")}</span>
        <label className="flex items-center gap-2 text-[13px]">
          <input
            type="checkbox"
            checked={data.owners_custom_urls}
            onChange={(event) => void save({ owners_custom_urls: event.target.checked })}
          />
          {t("Workspace owners may give a URL")}
        </label>
        <label className="flex items-center gap-2 text-[13px]">
          <input
            type="checkbox"
            checked={data.people_custom_urls}
            onChange={(event) => void save({ people_custom_urls: event.target.checked })}
          />
          {t("Each person may give a URL for their own key")}
        </label>
        <Field
          label={t("Private addresses they may reach")}
          hint={t(
            "One host or network per line, such as ollama.lan or 192.168.1.0/24. Others on a private network are refused.",
          )}
        >
          {(props) => (
            <textarea
              {...props}
              rows={3}
              className="w-full rounded-md border border-border bg-bg px-2.5 py-1.5 font-mono text-[12px]"
              value={networks ?? data.allowed_networks.join("\n")}
              onChange={(event) => setNetworks(event.target.value)}
              onBlur={() => {
                if (networks === null) return;
                void save({
                  allowed_networks: networks
                    .split("\n")
                    .map((line) => line.trim())
                    .filter(Boolean),
                });
                setNetworks(null);
              }}
            />
          )}
        </Field>
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-[13px] font-medium">{t("Models")}</span>
        {(["chat", "write", "edit", "image"] as const).map((feature) => (
          <Field
            key={feature}
            label={
              feature === "chat"
                ? t("Preferred model of the assistant")
                : feature === "write"
                  ? t("Preferred model for writing pages")
                  : feature === "edit"
                    ? t("Preferred model for editing text")
                    : t("Preferred model for images")
            }
            hint={
              feature === "chat"
                ? t("provider:model, such as anthropic:claude-sonnet. Used when a key has it.")
                : feature === "image"
                  ? t(
                      "provider:model, such as openai:gpt-image-1. Empty: the key's first image model.",
                    )
                  : t("Empty: the preferred model of the assistant.")
            }
          >
            {(props) => (
              <Input
                {...props}
                defaultValue={data.default_models[feature] ?? ""}
                key={data.default_models[feature] ?? ""}
                onBlur={(event) => {
                  const value = event.target.value.trim();
                  if (value === (data.default_models[feature] ?? "")) return;
                  void save((current) => {
                    const default_models = { ...current.default_models };
                    if (value) default_models[feature] = value;
                    else delete default_models[feature];
                    return { default_models };
                  });
                }}
              />
            )}
          </Field>
        ))}
        <p className="text-[12px] text-fg-faint">
          {t("Allowed models per provider, separated by commas. Empty: all of them.")}
        </p>
        <div className="grid grid-cols-[auto_1fr] items-center gap-x-2 gap-y-1">
          {PROVIDERS.map((provider) => (
            <div key={provider} className="contents text-[12px]">
              <span className="text-fg-muted">{providerLabel(provider)}</span>
              <Input
                aria-label={t("Allowed models of {{provider}}", {
                  provider: providerLabel(provider),
                })}
                className="h-7 text-[12px]"
                value={allowedText(provider)}
                onChange={(event) => setModels({ ...models, [provider]: event.target.value })}
                onBlur={() => {
                  if (models?.[provider] === undefined) return;
                  const ids = (models[provider] ?? "")
                    .split(",")
                    .map((id) => id.trim())
                    .filter(Boolean);
                  void save((current) => {
                    const allowed_models = { ...current.allowed_models };
                    if (ids.length) allowed_models[provider] = ids;
                    else delete allowed_models[provider];
                    return { allowed_models };
                  });
                  setModels(null);
                }}
              />
            </div>
          ))}
        </div>
      </div>

      <SemanticSettings data={data} save={save} />

      <PriceSettings data={data} save={save} />

      <Field label={t("Keep the assistant conversations (months)")} hint={t("0: forever.")}>
        {(props) => (
          <Input
            {...props}
            type="number"
            min={0}
            max={1200}
            className="w-28"
            defaultValue={data.retention_months}
            key={data.retention_months}
            onBlur={(event) => {
              const months = Number(event.target.value);
              if (Number.isInteger(months) && months >= 0 && months !== data.retention_months)
                void save({ retention_months: months });
            }}
          />
        )}
      </Field>
      <FormError>{error}</FormError>

      <div className="flex flex-col gap-2">
        <span className="text-[13px] font-medium">{levelName("global")}</span>
        <p className="text-[12px] text-fg-faint">
          {t("Usable in every workspace by the roles you choose.")}
        </p>
        <AiKeys level="global" />
      </div>
      <McpAdminSection open={open} />
    </div>
  );
}

type PriceRow = Schemas["PriceOut"];

/** A price as typed: empty is no price; null when unreadable. */
function priceValue(text: string): number | null | undefined {
  const value = parseTyped(text);
  return value === null || value >= 0 ? value : undefined;
}

function priceText(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : editedNumber(value);
}

/** The prices of the models and the currency (#76): the list shipped with Trameo until the
 * administrator changes it. */
function PriceSettings({
  data,
  save,
}: {
  data: Settings;
  save: (change: Partial<Settings>) => Promise<void>;
}) {
  const shippedApplies = data.currency === data.shipped_currency;
  const inForce: PriceRow[] = data.prices ?? (shippedApplies ? data.shipped_prices : []);
  const [rows, setRows] = useState<Record<string, string>[] | null>(null);
  const [invalid, setInvalid] = useState(false);
  const shown =
    rows ??
    inForce.map((p) => ({
      provider: p.provider,
      model: p.model,
      input: priceText(p.input),
      output: priceText(p.output),
      image: priceText(p.image),
    }));
  const change = (index: number, field: string, value: string) =>
    setRows(shown.map((row, i) => (i === index ? { ...row, [field]: value } : row)));
  const submit = async () => {
    const prices: PriceRow[] = [];
    for (const row of shown) {
      const values = [
        priceValue(row.input ?? ""),
        priceValue(row.output ?? ""),
        priceValue(row.image ?? ""),
      ];
      if (!row.model?.trim() || values.some((v) => v === undefined)) {
        setInvalid(true);
        return;
      }
      const [input = null, output = null, image = null] = values as (number | null)[];
      prices.push({
        provider: row.provider as Provider,
        model: row.model.trim(),
        input,
        output,
        image,
      });
    }
    setInvalid(false);
    await save({ prices });
    setRows(null);
  };
  return (
    <section className="flex flex-col gap-2" aria-labelledby="ai-prices-title">
      <span id="ai-prices-title" className="text-[13px] font-medium">
        {t("Prices")}
      </span>
      <p className="text-[12px] text-fg-faint">
        {t(
          "Used to count what AI costs and for quotas in money. A model without a price is counted in tokens only, and is not offered with a key whose quota is in money only. Prices are per million tokens, or per image.",
        )}
      </p>
      <Field label={t("Currency")} hint={t("A code such as USD, EUR or CHF.")}>
        {(props) => (
          <Input
            {...props}
            className="w-24 uppercase"
            maxLength={3}
            defaultValue={data.currency}
            key={data.currency}
            onBlur={(event) => {
              const code = event.target.value.trim().toUpperCase();
              if (/^[A-Z]{3}$/.test(code) && code !== data.currency) void save({ currency: code });
            }}
          />
        )}
      </Field>
      <p className="text-[12px] text-fg-muted">
        {data.prices
          ? t("Your prices, in {{currency}}.", { currency: data.currency })
          : shippedApplies
            ? t("The prices shipped with Trameo, in {{currency}}, as of {{date}}: check them.", {
                currency: data.shipped_currency,
                date: data.shipped_date,
              })
            : t("The prices shipped with Trameo are in {{currency}}: add yours.", {
                currency: data.shipped_currency,
              })}
      </p>
      <div className="max-h-80 overflow-auto rounded-md border border-border">
        <table className="w-full text-[12px]">
          <thead className="sticky top-0 bg-bg text-left text-fg-muted">
            <tr>
              <th className="px-2 py-1 font-normal">{t("Provider")}</th>
              <th className="px-2 py-1 font-normal">{t("Model")}</th>
              <th className="px-2 py-1 font-normal">{t("Input")}</th>
              <th className="px-2 py-1 font-normal">{t("Output")}</th>
              <th className="px-2 py-1 font-normal">{t("Image")}</th>
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {shown.map((row, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: rows have no id while edited
              <tr key={index} className="border-t border-border">
                <td className="px-1 py-0.5">
                  <Select
                    aria-label={t("Provider")}
                    className="h-7 min-w-44 text-[12px]"
                    value={row.provider}
                    onChange={(event) => change(index, "provider", event.target.value)}
                  >
                    {PROVIDERS.map((provider) => (
                      <option key={provider} value={provider}>
                        {providerLabel(provider)}
                      </option>
                    ))}
                  </Select>
                </td>
                {(["model", "input", "output", "image"] as const).map((field) => (
                  <td key={field} className="px-1 py-0.5">
                    <Input
                      aria-label={
                        field === "model"
                          ? t("Model")
                          : field === "input"
                            ? t("Input, per million tokens")
                            : field === "output"
                              ? t("Output, per million tokens")
                              : t("Per image")
                      }
                      inputMode={field === "model" ? undefined : "decimal"}
                      className={
                        field === "model" ? "h-7 min-w-40 text-[12px]" : "h-7 w-20 text-[12px]"
                      }
                      value={row[field] ?? ""}
                      onChange={(event) => change(index, field, event.target.value)}
                    />
                  </td>
                ))}
                <td className="px-1">
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t("Remove the price of {{model}}", { model: row.model })}
                    onClick={() => setRows(shown.filter((_, i) => i !== index))}
                  >
                    <Trash2 className="size-3.5" />
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {invalid && (
        <FormError>{t("Each price needs a model, and amounts of zero or more.")}</FormError>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          onClick={() =>
            setRows([...shown, { provider: "openai", model: "", input: "", output: "", image: "" }])
          }
        >
          {t("Add a price")}
        </Button>
        <Button disabled={rows === null} onClick={() => void submit()}>
          {t("Save the prices")}
        </Button>
        {(data.prices !== null || rows !== null) && (
          <Button
            variant="ghost"
            onClick={async () => {
              await save({ prices: null });
              setRows(null);
            }}
          >
            {t("Restore the prices shipped with Trameo")}
          </Button>
        )}
      </div>
    </section>
  );
}

/**
 * Semantic search (ADR 0033): the embedding model of a global key, the switch, and how far
 * the index is.
 */
function SemanticSettings({
  data,
  save,
}: {
  data: Settings;
  save: (change: Partial<Settings>) => Promise<void>;
}) {
  const keys = useQuery({
    queryKey: ["ai", "keys", "global", null],
    queryFn: async () =>
      (await api.GET("/api/v1/ai/keys", { params: { query: { level: "global" } } })).data ?? [],
  });
  const options = (keys.data ?? []).flatMap((key) =>
    key.models.filter((m) => m.embedding).map((model) => ({ key, model })),
  );
  const current =
    data.embedding_key && data.embedding_model
      ? `${data.embedding_key} ${data.embedding_model}`
      : "";
  const index = data.index;
  return (
    <div className="flex flex-col gap-2">
      <span className="text-[13px] font-medium">{t("Semantic search")}</span>
      <p className="text-[12px] text-fg-faint">
        {t(
          "Finds pages by meaning in search, and lets the assistant answer from the whole workspace. Once a model is chosen, the text of every page of the workspaces where AI is on is sent to its provider to be indexed, and kept up to date.",
        )}
      </p>
      <Field
        label={t("Embedding model")}
        hint={
          options.length === 0
            ? t(
                "Add an instance key whose provider offers embedding models (OpenAI, Mistral, Gemini, Voyage AI, self-hosted). For a key added before, list its models again.",
              )
            : t("Changing it indexes every page again.")
        }
      >
        {(props) => (
          <select
            {...props}
            value={current}
            onChange={(event) => {
              const [key = "", ...rest] = event.target.value.split(" ");
              void save(
                key
                  ? { embedding_key: key, embedding_model: rest.join(" ") }
                  : { embedding_key: null, embedding_model: null },
              );
            }}
            className="h-8 max-w-full rounded-md border border-border bg-bg px-2 text-[13px]"
          >
            <option value="">{t("None: no semantic search")}</option>
            {current && !options.some((o) => `${o.key.id} ${o.model.id}` === current) && (
              <option value={current}>{data.embedding_model}</option>
            )}
            {options.map(({ key, model }) => (
              <option key={`${key.id} ${model.id}`} value={`${key.id} ${model.id}`}>
                {`${key.label} · ${model.label}`}
              </option>
            ))}
          </select>
        )}
      </Field>
      {current && (
        <label className="flex items-center gap-2 text-[13px]">
          <input
            type="checkbox"
            checked={data.semantic_enabled}
            onChange={(event) => void save({ semantic_enabled: event.target.checked })}
          />
          {t("Semantic search is on")}
        </label>
      )}
      {current && data.semantic_enabled && (
        <p className="text-[12px] text-fg-muted">
          {index
            ? index.pending
              ? t("{{indexed}} pages indexed, {{pending}} waiting.", {
                  indexed: tokens(index.indexed),
                  pending: tokens(index.pending),
                })
              : t("{{indexed}} pages indexed, up to date.", { indexed: tokens(index.indexed) })
            : t("The key or the model cannot be used: nothing is indexed.")}
        </p>
      )}
    </div>
  );
}
