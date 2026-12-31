/**
 * Personal access tokens (#212, ADR 0037): in "My account", create, list and revoke one's
 * own; in "Administration", every token of the instance, revocable.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { currentFormats, dateTimeFormat, relativeTimeFormat, useFormats } from "@trameo/i18n";
import { Button, Field, FormError, Input, Select } from "@trameo/ui";
import { KeyRound, Plus, Trash2 } from "lucide-react";
import { type FormEvent, type ReactNode, useRef, useState } from "react";
import { answered, api } from "./api.ts";
import { CopyField } from "./CopyField.tsx";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";
import { notify } from "./toasts.tsx";

const OWN_KEY = ["me", "tokens"];
const ALL_KEY = ["admin", "tokens"];
const DAY = 24 * 60 * 60 * 1000;
const EXPIRIES = ["7", "30", "90", "365", "never"] as const;
type Expiry = (typeof EXPIRIES)[number];

type Token = {
  id: string;
  name: string;
  last_chars: string;
  // "save": given to a client that only saves to the reading list (ADR 0060).
  access: "read" | "write" | "save";
  workspace_ids?: string[] | null;
  created_at: string;
  expires_at?: string | null;
  expired: boolean;
  last_used_at?: string | null;
  // Given to an application through OAuth (#498): it renews it until `expires_at`.
  application?: boolean;
};

function formatDate(iso: string): string {
  return dateTimeFormat(currentFormats(), { dateStyle: "medium" }).format(Date.parse(iso));
}

function formatUse(iso: string | null | undefined, now: number): string {
  if (!iso) return t("never used");
  const minutes = Math.round((now - Date.parse(iso)) / 60_000);
  if (minutes < 60) return t("used within the last hour");
  if (minutes < 24 * 60)
    return t("used {{when}}", {
      when: relativeTimeFormat(currentFormats()).format(-Math.round(minutes / 60), "hour"),
    });
  return t("used on {{date}}", { date: formatDate(iso) });
}

function expiryLabel(expiry: Expiry): string {
  switch (expiry) {
    case "7":
      return t("7 days");
    case "30":
      return t("30 days");
    case "90":
      return t("90 days");
    case "365":
      return t("1 year");
    case "never":
      return t("No expiry");
  }
}

function TokenSummary({ token, now }: { token: Token; now: number }) {
  const parts = [
    ...(token.access === "save"
      ? [t("Only saves to the reading list")]
      : [
          token.access === "read" ? t("Read only") : t("Read and write"),
          token.workspace_ids
            ? t("{{count}} workspaces", { count: token.workspace_ids.length })
            : t("All workspaces"),
        ]),
    token.expired
      ? t("expired on {{date}}", { date: formatDate(token.expires_at ?? token.created_at) })
      : token.application && token.expires_at
        ? t("renewed by the application until {{date}}", { date: formatDate(token.expires_at) })
        : token.expires_at
          ? t("expires on {{date}}", { date: formatDate(token.expires_at) })
          : t("no expiry"),
    formatUse(token.last_used_at, now),
  ];
  return <p className="text-[12px] text-fg-muted">{parts.join(" · ")}</p>;
}

function TokenName({ token }: { token: Token }) {
  return (
    <p className="flex items-center gap-2 truncate text-[13px] font-medium">
      <span className="truncate">{token.name}</span>
      <span className="font-mono text-[11px] font-normal text-fg-muted">
        trm_…{token.last_chars}
      </span>
      {(token.application || token.access === "save") && (
        <span className="rounded bg-bg-active px-1.5 py-0.5 text-[11px] font-normal text-fg-muted">
          {t("Connected application")}
        </span>
      )}
      {token.expired && (
        <span className="rounded bg-danger-subtle px-1.5 py-0.5 text-[11px] font-normal text-danger">
          {t("Expired")}
        </span>
      )}
    </p>
  );
}

/** My account → API tokens. */
export function OwnTokensSection() {
  useFormats();
  const queryClient = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<{ name: string; token: string } | null>(null);
  const copies = useRef(0);
  const [error, setError] = useState<string | null>(null);
  const tokens = useQuery({
    queryKey: OWN_KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/me/tokens");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    gcTime: 0,
  });

  const revoke = async (id: string) => {
    const { error } = await answered(
      api.DELETE("/api/v1/me/tokens/{token_id}", {
        params: { path: { token_id: id } },
      }),
    );
    setError(error ? errorMessage(error) : null);
    await queryClient.invalidateQueries({ queryKey: OWN_KEY });
  };

  const list = tokens.data;
  const now = Date.now();
  return (
    <div className="flex flex-col gap-3">
      <p className="text-[12px] text-fg-muted">
        {t(
          "A token lets a script or another application use Trameo in your name. It never has more rights than you.",
        )}
      </p>
      {created && (
        <div className="flex flex-col gap-2 rounded-md border border-accent bg-accent-subtle p-3">
          <p className="text-[13px] font-medium">
            {t("Token “{{name}}” created", { name: created.name })}
          </p>
          <p className="text-[12px] text-fg-muted">
            {t("Copy it now: it will not be shown again.")}
          </p>
          <CopyField
            value={created.token}
            label={t("New token")}
            failedMessage={t("Copy failed: select the token and press Ctrl+C (⌘C).")}
            onCopied={() => {
              copies.current += 1;
              if (copies.current === 3) notify(t("I think it's copied."));
            }}
          />
          <div>
            <Button variant="ghost" onClick={() => setCreated(null)}>
              {t("Done")}
            </Button>
          </div>
        </div>
      )}
      {creating ? (
        <NewTokenForm
          onCancel={() => setCreating(false)}
          onCreated={async (token) => {
            setCreating(false);
            copies.current = 0;
            setCreated(token);
            await queryClient.invalidateQueries({ queryKey: OWN_KEY });
          }}
        />
      ) : (
        <div>
          <Button onClick={() => setCreating(true)}>
            <Plus className="size-4" />
            {t("New token")}
          </Button>
        </div>
      )}
      {!list ? (
        <p className="text-[12px] text-fg-muted">
          {tokens.isError ? tokens.error.message : t("Loading…")}
        </p>
      ) : list.length === 0 ? (
        <p className="text-[12px] text-fg-muted">{t("No token yet.")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
          {list.map((token) => (
            <TokenRow key={token.id} token={token} now={now} onRevoke={revoke} />
          ))}
        </ul>
      )}
      <FormError>{error}</FormError>
    </div>
  );
}

/** A token of a list, with its button to revoke it; `children` go under its name. */
function TokenRow({
  token,
  now,
  onRevoke,
  children,
}: {
  token: Token;
  now: number;
  onRevoke: (id: string) => Promise<void>;
  children?: ReactNode;
}) {
  return (
    <li className="flex items-center gap-3 px-3 py-2">
      <KeyRound className="size-4 shrink-0 text-fg-muted" aria-hidden />
      <div className="min-w-0 flex-1">
        <TokenName token={token} />
        {children}
        <TokenSummary token={token} now={now} />
      </div>
      <Button
        variant="ghost"
        onClick={() => void onRevoke(token.id)}
        aria-label={t("Revoke {{name}}", { name: token.name })}
      >
        <Trash2 className="size-3.5" />
        {t("Revoke")}
      </Button>
    </li>
  );
}

function NewTokenForm({
  onCancel,
  onCreated,
}: {
  onCancel: () => void;
  onCreated: (token: { name: string; token: string }) => void | Promise<void>;
}) {
  const [name, setName] = useState("");
  const [access, setAccess] = useState<"read" | "write">("read");
  const [expiry, setExpiry] = useState<Expiry>("30");
  const [everywhere, setEverywhere] = useState(true);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const workspaces = useQuery({
    queryKey: ["workspaces", "for-token"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!everywhere && chosen.size === 0) {
      setError(t("Choose at least one workspace, or all of them"));
      return;
    }
    setBusy(true);
    const { data, error } = await answered(
      api.POST("/api/v1/me/tokens", {
        body: {
          name,
          access,
          workspace_ids: everywhere ? null : [...chosen],
          expires_at:
            expiry === "never" ? null : new Date(Date.now() + Number(expiry) * DAY).toISOString(),
        },
      }),
    );
    setBusy(false);
    if (error || !data) {
      setError(errorMessage(error));
      return;
    }
    await onCreated({ name: data.name, token: data.token });
  };

  return (
    <form
      className="flex flex-col gap-3 rounded-md border border-border p-3"
      onSubmit={(event) => void submit(event)}
    >
      <Field label={t("Name")}>
        {(props) => (
          <Input
            {...props}
            required
            maxLength={100}
            placeholder={t("What the token is for")}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        )}
      </Field>
      <div className="flex gap-3">
        <div className="flex-1">
          <Field label={t("Access")}>
            {(props) => (
              <Select
                {...props}
                value={access}
                onChange={(event) => setAccess(event.target.value as "read" | "write")}
              >
                <option value="read">{t("Read only")}</option>
                <option value="write">{t("Read and write")}</option>
              </Select>
            )}
          </Field>
        </div>
        <div className="flex-1">
          <Field label={t("Expires after")}>
            {(props) => (
              <Select
                {...props}
                value={expiry}
                onChange={(event) => setExpiry(event.target.value as Expiry)}
              >
                {EXPIRIES.map((value) => (
                  <option key={value} value={value}>
                    {expiryLabel(value)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
      </div>
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1 text-[12px] font-medium text-fg-muted">{t("Workspaces")}</legend>
        <label className="flex items-center gap-2 text-[13px]">
          <input
            type="radio"
            name="token-workspaces"
            checked={everywhere}
            onChange={() => setEverywhere(true)}
          />
          {t("All my workspaces, including future ones")}
        </label>
        <label className="flex items-center gap-2 text-[13px]">
          <input
            type="radio"
            name="token-workspaces"
            checked={!everywhere}
            onChange={() => setEverywhere(false)}
          />
          {t("Only these workspaces:")}
        </label>
        {!everywhere && (
          <ul className="ms-6 flex flex-col gap-1">
            {(workspaces.data ?? []).map((workspace) => (
              <li key={workspace.id}>
                <label className="flex items-center gap-2 text-[13px]">
                  <input
                    type="checkbox"
                    checked={chosen.has(workspace.id)}
                    onChange={(event) => {
                      const next = new Set(chosen);
                      if (event.target.checked) next.add(workspace.id);
                      else next.delete(workspace.id);
                      setChosen(next);
                    }}
                  />
                  {workspace.personal ? t("Personal workspace") : workspace.name}
                </label>
              </li>
            ))}
          </ul>
        )}
      </fieldset>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button type="submit" disabled={busy || !name.trim()}>
          {t("Create token")}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t("Cancel")}
        </Button>
      </div>
    </form>
  );
}

/** Administration → API tokens: every token of the instance, with its owner. */
export function AdminTokensSection({ open }: { open: boolean }) {
  useFormats();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const tokens = useQuery({
    queryKey: ALL_KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/admin/tokens");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    enabled: open,
    gcTime: 0,
  });

  const revoke = async (id: string) => {
    const { error } = await answered(
      api.DELETE("/api/v1/admin/tokens/{token_id}", {
        params: { path: { token_id: id } },
      }),
    );
    setError(error ? errorMessage(error) : null);
    await queryClient.invalidateQueries({ queryKey: ALL_KEY });
  };

  const list = tokens.data;
  const now = Date.now();
  return (
    <div className="flex flex-col gap-3">
      <p className="text-[12px] text-fg-muted">
        {t("Every access token of the instance. Revoking one stops it at once.")}
      </p>
      {!list ? (
        <p className="text-[12px] text-fg-muted">
          {tokens.isError ? tokens.error.message : t("Loading…")}
        </p>
      ) : list.length === 0 ? (
        <p className="text-[12px] text-fg-muted">{t("No token on this instance.")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
          {list.map((token) => (
            <TokenRow key={token.id} token={token} now={now} onRevoke={revoke}>
              <p className="truncate text-[12px]">
                {token.owner_name} · {token.owner_email}
              </p>
            </TokenRow>
          ))}
        </ul>
      )}
      <FormError>{error}</FormError>
    </div>
  );
}
