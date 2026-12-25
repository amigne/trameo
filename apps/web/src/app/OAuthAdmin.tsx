/**
 * Administration → Connected applications (#498, ADR 0059): whether AI assistants may
 * connect through OAuth, and which ones; the applications registered, to approve or forget.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { currentFormats, dateTimeFormat, useFormats } from "@trameo/i18n";
import { Button, Field, FormError, Select } from "@trameo/ui";
import { Check, Trash2, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";

const KEY = ["admin", "oauth"];
type Policy = Schemas["OAuthSettingsIn"]["policy"];

function policyLabel(policy: Policy): string {
  switch (policy) {
    case "off":
      return t("Off: no application can connect");
    case "open":
      return t("Any application");
    case "allowlist":
      return t("Applications that redirect to the hosts below");
    case "approval":
      return t("Each application, once approved by an administrator");
  }
}

export function OAuthAdminSection({ open }: { open: boolean }) {
  useFormats();
  const queryClient = useQueryClient();
  const settings = useQuery({
    queryKey: KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/admin/oauth");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    enabled: open,
    gcTime: 0,
  });
  const [policy, setPolicy] = useState<Policy>("off");
  const [hosts, setHosts] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (!settings.data) return;
    setPolicy(settings.data.policy);
    setHosts(settings.data.hosts.join("\n"));
  }, [settings.data]);

  const store = (data: Schemas["OAuthSettingsOut"]) => queryClient.setQueryData(KEY, data);
  const save = async () => {
    setError(null);
    setSaved(false);
    const { data, error: refused } = await api.PUT("/api/v1/admin/oauth", {
      body: { policy, hosts: hosts.split(/[\s,]+/).filter(Boolean) },
    });
    if (refused || !data) {
      setError(errorMessage(refused));
      return;
    }
    store(data);
    setSaved(true);
  };
  const approve = async (id: string) => {
    const { data, error: refused } = await api.POST(
      "/api/v1/admin/oauth/clients/{client_id}/approve",
      { params: { path: { client_id: id } } },
    );
    if (refused || !data) setError(errorMessage(refused));
    else store(data);
  };
  const forget = async (id: string) => {
    const { data, error: refused } = await api.DELETE("/api/v1/admin/oauth/clients/{client_id}", {
      params: { path: { client_id: id } },
    });
    if (refused || !data) setError(errorMessage(refused));
    else store(data);
  };

  if (!settings.data) {
    return (
      <p className="text-[12px] text-fg-muted">
        {settings.isError ? settings.error.message : t("Loading…")}
      </p>
    );
  }
  const date = (iso: string) =>
    dateTimeFormat(currentFormats(), { dateStyle: "medium" }).format(Date.parse(iso));
  return (
    <div className="flex flex-col gap-4">
      <p className="text-[12px] text-fg-muted">
        {t(
          "AI assistants that add Trameo as a connector (Claude, ChatGPT…) connect through OAuth: each person signs in and chooses what the application may reach. Its token is listed in their API tokens.",
        )}
      </p>
      <Field label={t("Applications allowed to connect")}>
        {(props) => (
          <Select
            {...props}
            value={policy}
            onChange={(event) => {
              setPolicy(event.target.value as Policy);
              setSaved(false);
            }}
          >
            {(["off", "open", "allowlist", "approval"] as const).map((value) => (
              <option key={value} value={value}>
                {policyLabel(value)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      {policy !== "off" && !settings.data.public_url_set && (
        <p
          role="alert"
          className="flex items-start gap-2 rounded-md bg-warning/10 px-3 py-2 text-[12px] text-fg"
        >
          <TriangleAlert aria-hidden className="mt-0.5 size-3.5 shrink-0 text-warning" />
          {t(
            "No application can connect until the public address of the server is set: fill in TRAMEO_PUBLIC_URL in its .env file, then start it again.",
          )}
        </p>
      )}
      {policy === "allowlist" && (
        <label className="flex flex-col gap-1 text-[12px] font-medium text-fg-muted">
          {t("Allowed hosts, one per line (*.example.org for its subdomains)")}
          <textarea
            rows={4}
            className="w-full rounded-md border border-border bg-bg px-2.5 py-1.5 font-mono text-[12px] font-normal text-fg"
            value={hosts}
            placeholder={"claude.ai\nchatgpt.com\nlocalhost"}
            onChange={(event) => {
              setHosts(event.target.value);
              setSaved(false);
            }}
          />
        </label>
      )}
      <div className="flex items-center gap-2">
        <Button onClick={() => void save()}>{t("Save")}</Button>
        {saved && <span className="text-[12px] text-fg-muted">{t("Saved.")}</span>}
      </div>
      <FormError>{error}</FormError>
      <section className="flex flex-col gap-2" aria-labelledby="oauth-clients-title">
        <h3 id="oauth-clients-title" className="text-[13px] font-semibold">
          {t("Registered applications")}
        </h3>
        {settings.data.clients.length === 0 ? (
          <p className="text-[12px] text-fg-muted">{t("No application yet.")}</p>
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
            {settings.data.clients.map((client) => (
              <li key={client.id} className="flex items-center gap-3 px-3 py-2">
                <div className="min-w-0 flex-1">
                  <p className="flex items-center gap-2 truncate text-[13px] font-medium">
                    <span className="truncate">{client.name}</span>
                    {!client.allowed && (
                      <span className="rounded border border-warning px-1.5 py-0.5 text-[11px] font-normal text-warning">
                        {client.approved ? t("Not allowed") : t("Waiting for approval")}
                      </span>
                    )}
                  </p>
                  <p className="truncate text-[12px] text-fg-muted">
                    {[
                      client.redirect_uris.join(", "),
                      t("registered on {{date}}", { date: date(client.created_at) }),
                      t("{{count}} connections", { count: client.grants }),
                    ].join(" · ")}
                  </p>
                </div>
                {!client.approved && (
                  <Button
                    size="sm"
                    aria-label={t("Approve {{name}}", { name: client.name })}
                    onClick={() => void approve(client.id)}
                  >
                    <Check />
                    {t("Approve")}
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={t("Forget {{name}}", { name: client.name })}
                  title={t("Forget the application and disconnect it everywhere")}
                  onClick={() => void forget(client.id)}
                >
                  <Trash2 />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
