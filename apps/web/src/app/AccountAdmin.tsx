/** Administration of the accounts of the instance (#39): roles, disabling, passwords, deletion. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { formatSize } from "@trameo/editor";
import {
  Button,
  FormError,
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
} from "@trameo/ui";
import {
  Ban,
  CircleCheck,
  KeyRound,
  MoreHorizontal,
  Shield,
  ShieldOff,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { answered, api } from "./api.ts";
import { CopyField } from "./CopyField.tsx";
import { t } from "./i18n.ts";
import { errorMessage, useSession, useUser } from "./session.tsx";
import { ShownError, shownMessage } from "./shown-error.ts";
import { useRefreshWorkspaces } from "./workspace.tsx";

type Account = Schemas["AccountOut"];
type Preview = Schemas["DeletionPreview"];

/** An action waiting for confirmation, or its result. */
type Pending =
  | { kind: "disable"; account: Account }
  | { kind: "password"; account: Account; password?: string }
  | { kind: "delete"; account: Account; preview?: Preview };

const usersKey = ["admin", "users"] as const;

/** Space taken by the files the account added, and its quota if any (#290). */
function storageLine(account: Account): string {
  const used = formatSize(account.storage_bytes ?? 0);
  const quota = account.storage_quota_bytes;
  return quota
    ? t("Files: {{used}} of {{quota}}", { used, quota: formatSize(quota) })
    : t("Files: {{used}}", { used });
}

export function AccountsSection({ open }: { open: boolean }) {
  const me = useUser();
  const { refresh } = useSession();
  const refreshWorkspaces = useRefreshWorkspaces();
  const queryClient = useQueryClient();
  const users = useQuery({
    queryKey: usersKey,
    enabled: open,
    queryFn: async () => (await api.GET("/api/v1/users")).data ?? [],
  });
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = () => queryClient.invalidateQueries({ queryKey: usersKey });
  const fail = (e: unknown) => setError(shownMessage(e, t("An error occurred.")));

  const update = useMutation({
    mutationFn: async ({ id, ...body }: { id: string; is_admin?: boolean; disabled?: boolean }) => {
      const { data, error } = await answered(
        api.PATCH("/api/v1/users/{user_id}", {
          params: { path: { user_id: id } },
          body,
        }),
      );
      if (error || !data) throw new ShownError(errorMessage(error));
      return data;
    },
    onSuccess: async (data) => {
      setError(null);
      setPending(null);
      await reload();
      // Stepping down: the administration closes for this account.
      if (data.id === me.id) await refresh();
    },
    onError: fail,
  });

  const resetPassword = useMutation({
    mutationFn: async (account: Account) => {
      const { data, error } = await answered(
        api.POST("/api/v1/users/{user_id}/password", {
          params: { path: { user_id: account.id } },
        }),
      );
      if (error || !data) throw new ShownError(errorMessage(error));
      return { account, password: data.password };
    },
    onSuccess: ({ account, password }) => {
      setError(null);
      setPending({ kind: "password", account, password });
    },
    onError: fail,
  });

  const askDelete = async (account: Account) => {
    setError(null);
    setPending({ kind: "delete", account });
    const { data, error } = await answered(
      api.GET("/api/v1/users/{user_id}/deletion", {
        params: { path: { user_id: account.id } },
      }),
    );
    if (error || !data) {
      setPending(null);
      setError(errorMessage(error));
      return;
    }
    setPending({ kind: "delete", account, preview: data });
  };

  const remove = useMutation({
    mutationFn: async (account: Account) => {
      const { error } = await answered(
        api.DELETE("/api/v1/users/{user_id}", {
          params: { path: { user_id: account.id } },
        }),
      );
      if (error) throw new ShownError(errorMessage(error));
    },
    onSuccess: async () => {
      setError(null);
      setPending(null);
      await Promise.all([reload(), refreshWorkspaces()]);
    },
    onError: fail,
  });

  return (
    <div className="flex flex-col gap-2">
      <ul className="flex flex-col divide-y divide-border">
        {(users.data ?? []).map((account) => {
          const self = account.id === me.id;
          return (
            <li key={account.id} className="flex flex-col gap-2 py-1.5">
              <div className="flex items-center gap-2">
                <div className="min-w-0 flex-1">
                  <p className={account.disabled ? "truncate text-fg-faint" : "truncate"}>
                    {account.name}
                    {self && <span className="text-fg-faint"> · {t("you")}</span>}
                  </p>
                  <p className="truncate text-[12px] text-fg-faint">{account.email}</p>
                  <p className="truncate text-[12px] text-fg-faint">{storageLine(account)}</p>
                </div>
                {account.disabled && (
                  <span className="text-[12px] text-danger">{t("Disabled")}</span>
                )}
                {account.is_admin && (
                  <span className="text-[12px] text-fg-muted">{t("Administrator")}</span>
                )}
                <Menu>
                  <MenuTrigger asChild>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t("Actions on {{name}}", { name: account.name })}
                      title={t("Actions")}
                    >
                      <MoreHorizontal className="size-4" />
                    </Button>
                  </MenuTrigger>
                  <MenuContent align="end">
                    {account.is_admin ? (
                      <MenuItem
                        icon={ShieldOff}
                        onSelect={() => update.mutate({ id: account.id, is_admin: false })}
                      >
                        {t("Remove administrator")}
                      </MenuItem>
                    ) : (
                      <MenuItem
                        icon={Shield}
                        onSelect={() => update.mutate({ id: account.id, is_admin: true })}
                      >
                        {t("Make administrator")}
                      </MenuItem>
                    )}
                    {!self && (
                      <>
                        {account.disabled ? (
                          <MenuItem
                            icon={CircleCheck}
                            onSelect={() => update.mutate({ id: account.id, disabled: false })}
                          >
                            {t("Re-enable the account")}
                          </MenuItem>
                        ) : (
                          <MenuItem
                            icon={Ban}
                            onSelect={() => setPending({ kind: "disable", account })}
                          >
                            {t("Disable the account")}
                          </MenuItem>
                        )}
                        <MenuItem
                          icon={KeyRound}
                          onSelect={() => setPending({ kind: "password", account })}
                        >
                          {t("Reset the password")}
                        </MenuItem>
                        <MenuSeparator />
                        <MenuItem icon={Trash2} danger onSelect={() => void askDelete(account)}>
                          {t("Delete the account")}
                        </MenuItem>
                      </>
                    )}
                  </MenuContent>
                </Menu>
              </div>
              {pending?.account.id === account.id && (
                <Confirmation
                  pending={pending}
                  busy={update.isPending || resetPassword.isPending || remove.isPending}
                  onCancel={() => setPending(null)}
                  onConfirm={() => {
                    if (pending.kind === "disable")
                      update.mutate({ id: account.id, disabled: true });
                    else if (pending.kind === "password") resetPassword.mutate(account);
                    else remove.mutate(account);
                  }}
                />
              )}
            </li>
          );
        })}
      </ul>
      <FormError>{error}</FormError>
    </div>
  );
}

function Confirmation({
  pending,
  busy,
  onCancel,
  onConfirm,
}: {
  pending: Pending;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const name = pending.account.name;
  if (pending.kind === "password" && pending.password) {
    return (
      <div className="flex flex-col gap-1.5 rounded-lg bg-accent-subtle p-3">
        <p className="text-[12px] text-fg-muted">
          {t(
            "Temporary password of {{name}}: give it to them so they can sign in within 7 days. They will choose their own password right after. It will not be shown again.",
            { name },
          )}
        </p>
        <CopyField
          value={pending.password}
          label={t("Temporary password")}
          failedMessage={t("Copy failed: select the password and press Ctrl+C (⌘C).")}
        />
        <div>
          <Button size="sm" onClick={onCancel}>
            {t("Done")}
          </Button>
        </div>
      </div>
    );
  }
  let text: React.ReactNode;
  let action: string;
  if (pending.kind === "disable") {
    text = t(
      "{{name}} will be signed out everywhere and will no longer be able to sign in until the account is re-enabled. Their content stays in place.",
      { name },
    );
    action = t("Disable");
  } else if (pending.kind === "password") {
    text = t(
      "{{name}} will be signed out everywhere and will sign in with a new temporary password, shown here once.",
      { name },
    );
    action = t("Reset the password");
  } else {
    text = <DeletionText name={name} preview={pending.preview} />;
    action = t("Delete the account");
  }
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
      <div className="text-[12px] text-fg-muted">{text}</div>
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="primary"
          disabled={busy || (pending.kind === "delete" && !pending.preview)}
          onClick={onConfirm}
        >
          {action}
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          {t("Cancel")}
        </Button>
      </div>
    </div>
  );
}

function DeletionText({ name, preview }: { name: string; preview: Preview | undefined }) {
  if (!preview) return <p>{t("Loading…")}</p>;
  const names = (list: { name: string }[]) => list.map((w) => `“${w.name}”`).join(", ");
  return (
    <div className="flex flex-col gap-1">
      <p>{t("The account of {{name}} will be deleted for good. No content is lost:", { name })}</p>
      <ul className="list-disc pl-5">
        {preview.personal_workspace && (
          <li>
            {t(
              "their personal workspace “{{workspace}}” becomes a shared workspace, and you become its owner",
              { workspace: preview.personal_workspace.name },
            )}
          </li>
        )}
        {preview.handed_over.length > 0 && (
          <li>
            {t("you become the owner of the shared workspaces they alone owned: {{list}}", {
              list: names(preview.handed_over),
            })}
          </li>
        )}
        {preview.left.length > 0 && (
          <li>
            {t("they leave the other shared workspaces: {{list}}", {
              list: names(preview.left),
            })}
          </li>
        )}
      </ul>
    </div>
  );
}
