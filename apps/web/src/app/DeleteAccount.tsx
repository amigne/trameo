/**
 * Deleting one's own account (#43), from "My account": says beforehand what goes, offers
 * an export of the personal workspace, and is confirmed with the password.
 */
import { useQuery } from "@tanstack/react-query";
import { Button, Field, FormError, Input } from "@trameo/ui";
import { Download, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { answered, api } from "./api.ts";
import { ExportDialog } from "./ExportDialog.tsx";
import { t } from "./i18n.ts";
import { errorMessage, forgetDevice } from "./session.tsx";

const names = (list: { name: string }[]) => list.map((w) => `“${w.name}”`).join(", ");

export function DeleteAccount() {
  const [asked, setAsked] = useState(false);
  if (!asked) {
    return (
      <div>
        <Button className="text-danger" onClick={() => setAsked(true)}>
          <Trash2 className="size-4" />
          {t("Delete my account…")}
        </Button>
      </div>
    );
  }
  return <DeleteAccountForm onCancel={() => setAsked(false)} />;
}

function DeleteAccountForm({ onCancel }: { onCancel: () => void }) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const preview = useQuery({
    queryKey: ["me", "deletion"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/me/deletion");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    gcTime: 0,
  });

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    const { error } = await answered(api.DELETE("/api/v1/me", { body: { password } }));
    if (error) {
      setBusy(false);
      setError(errorMessage(error));
      void preview.refetch();
      return;
    }
    await forgetDevice();
    location.assign("/");
  };

  const cancel = (
    <Button variant="ghost" onClick={onCancel}>
      {t("Cancel")}
    </Button>
  );
  const data = preview.data;
  if (!data) {
    return (
      <div className="flex flex-col gap-3 text-[12px] text-fg-muted">
        <p>{preview.isError ? preview.error.message : t("Loading…")}</p>
        <div>{cancel}</div>
      </div>
    );
  }
  if (data.last_admin || data.owned.length > 0) {
    return (
      <div className="flex flex-col gap-3 text-[12px] text-fg-muted">
        {data.last_admin && (
          <p>
            {t(
              "You are the only administrator of the instance: make another account an administrator before deleting yours.",
            )}
          </p>
        )}
        {data.owned.length > 0 && (
          <p>
            {t(
              "You alone own the shared workspaces {{list}}: make another member their owner, or delete them, before deleting your account.",
              { list: names(data.owned) },
            )}
          </p>
        )}
        <div>{cancel}</div>
      </div>
    );
  }
  const personal = data.personal_workspace;
  return (
    <form className="flex flex-col gap-3" onSubmit={submit}>
      <div className="flex flex-col gap-1 text-[12px] text-fg-muted">
        <p>{t("Your account will be deleted for good and signed out on all your devices:")}</p>
        <ul className="list-disc pl-5">
          {personal && (
            <li>
              {t(
                "your personal workspace “{{workspace}}” is deleted with its pages; an administrator can still restore it for a while, after that it is erased for good",
                { workspace: personal.name },
              )}
            </li>
          )}
          {data.left.length > 0 && (
            <li>{t("you leave the shared workspaces: {{list}}", { list: names(data.left) })}</li>
          )}
        </ul>
      </div>
      {personal && (
        <div>
          <Button size="sm" onClick={() => setExporting(true)}>
            <Download className="size-4" />
            {t("Export my personal workspace")}
          </Button>
          <ExportDialog
            workspaceId={personal.id}
            workspaceName={personal.name}
            open={exporting}
            onOpenChange={setExporting}
          />
        </div>
      )}
      <Field label={t("Password")}>
        {(props) => (
          <Input
            {...props}
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        )}
      </Field>
      <FormError>{error}</FormError>
      <div className="flex gap-2">
        <Button
          type="submit"
          variant="primary"
          className="bg-danger hover:bg-danger"
          disabled={!password || busy}
        >
          {t("Delete my account")}
        </Button>
        {cancel}
      </div>
    </form>
  );
}
