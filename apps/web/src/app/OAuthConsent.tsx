/**
 * The consent of OAuth for MCP connectors (#498, ADR 0059): an application asks to reach
 * the person's workspaces; they choose which ones and the access, or refuse. The answer
 * sends them back to the application.
 */
import { useQuery } from "@tanstack/react-query";
import { Button, Field, FormError, Select } from "@trameo/ui";
import { useState } from "react";
import { AuthCard } from "./AuthScreens.tsx";
import { answered, api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage, useSession } from "./session.tsx";

function requestOf(search: string) {
  const params = new URLSearchParams(search);
  const value = (name: string) => params.get(name) ?? "";
  return {
    client_id: value("client_id"),
    redirect_uri: value("redirect_uri"),
    response_type: value("response_type"),
    code_challenge: value("code_challenge"),
    code_challenge_method: value("code_challenge_method"),
    scope: value("scope"),
    state: params.get("state"),
    resource: params.get("resource"),
  };
}

export function OAuthConsent() {
  const { state, logout } = useSession();
  const [request] = useState(() => requestOf(location.search));
  const asked = useQuery({
    queryKey: ["oauth", "authorization", request],
    queryFn: async () => {
      const { data, error } = await answered(
        api.GET("/api/v1/oauth/authorization", { params: { query: request } }),
      );
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    retry: false,
  });
  const workspaces = useQuery({
    queryKey: ["workspaces", "for-oauth"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
  const [access, setAccess] = useState<"read" | "write" | null>(null);
  const [everywhere, setEverywhere] = useState(true);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const title = t("Connect an application");
  if (asked.isPending) return <AuthCard title={title}>{t("Loading…")}</AuthCard>;
  if (asked.isError) {
    return (
      <AuthCard title={title} intro={asked.error.message}>
        <Button onClick={() => location.assign("/")}>{t("Open Trameo")}</Button>
      </AuthCard>
    );
  }
  const chosenAccess = access ?? asked.data.access;

  const answer = async (allow: boolean) => {
    if (allow && !everywhere && chosen.size === 0) {
      setError(t("Choose at least one workspace, or all of them"));
      return;
    }
    setBusy(true);
    setError(null);
    const { data, error: refused } = await answered(
      api.POST("/api/v1/oauth/authorization", {
        body: {
          ...request,
          allow,
          access: chosenAccess,
          workspace_ids: everywhere ? null : [...chosen],
        },
      }),
    );
    if (refused || !data) {
      setBusy(false);
      setError(errorMessage(refused));
      return;
    }
    location.assign(data.redirect_to);
  };

  return (
    <AuthCard
      title={title}
      intro={t("“{{name}}” asks to reach your Trameo workspaces, as {{account}}.", {
        name: asked.data.client_name,
        account: state.kind === "user" ? state.user.email : "",
      })}
    >
      <div className="flex flex-col gap-3.5">
        <p className="text-[12px] text-fg-muted">
          {t(
            "Once you allow it, you go back to {{host}}. Allow only an application you are setting up yourself.",
            { host: asked.data.redirect_host },
          )}
        </p>
        <Field label={t("Access")}>
          {(props) => (
            <Select
              {...props}
              value={chosenAccess}
              onChange={(event) => setAccess(event.target.value as "read" | "write")}
            >
              <option value="read">{t("Read only")}</option>
              <option value="write">{t("Read and write")}</option>
            </Select>
          )}
        </Field>
        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 text-[12px] font-medium text-fg-muted">{t("Workspaces")}</legend>
          <label className="flex items-center gap-2 text-[13px]">
            <input
              type="radio"
              name="oauth-workspaces"
              checked={everywhere}
              onChange={() => setEverywhere(true)}
            />
            {t("All my workspaces, including future ones")}
          </label>
          <label className="flex items-center gap-2 text-[13px]">
            <input
              type="radio"
              name="oauth-workspaces"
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
        <p className="text-[12px] text-fg-faint">
          {t(
            "The application acts with your rights. You can disconnect it at any time in My account › API tokens.",
          )}
        </p>
        <FormError>{error}</FormError>
        <div className="flex gap-2">
          <Button
            variant="primary"
            disabled={busy}
            className="justify-center"
            onClick={() => void answer(true)}
          >
            {t("Allow")}
          </Button>
          <Button variant="ghost" disabled={busy} onClick={() => void answer(false)}>
            {t("Refuse")}
          </Button>
          <Button variant="ghost" className="ms-auto" onClick={() => void logout()}>
            {t("Sign out")}
          </Button>
        </div>
      </div>
    </AuthCard>
  );
}
