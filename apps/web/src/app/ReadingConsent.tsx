/**
 * The consent to connect a client that saves web pages (#889, ADR 0060). The client shows a
 * code and opens this page; the person checks that the code is the same, then allows it or
 * not. The client collects its answer by itself.
 */
import { useQuery } from "@tanstack/react-query";
import { Button, Field, FormError, Input } from "@trameo/ui";
import { type FormEvent, useState } from "react";
import { AuthCard } from "./AuthScreens.tsx";
import { answered as answerOf, api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage, useSession } from "./session.tsx";

export function ReadingConsent() {
  const { state, logout } = useSession();
  const [code, setCode] = useState(() => new URLSearchParams(location.search).get("code") ?? "");
  const [typed, setTyped] = useState("");
  const [answered, setAnswered] = useState<"allowed" | "refused" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const asked = useQuery({
    queryKey: ["reading-list", "connection", code],
    queryFn: async () => {
      const { data, error } = await answerOf(
        api.GET("/api/v1/reading-list/connections/{code}", { params: { path: { code } } }),
      );
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    enabled: code !== "" && answered === null,
    retry: false,
    refetchOnWindowFocus: false,
    gcTime: 0,
  });

  const title = t("Connect an application");
  if (answered !== null) {
    return (
      <AuthCard
        title={title}
        intro={
          answered === "allowed"
            ? t("It is connected. You can close this tab and go back to the application.")
            : t("It was refused. You can close this tab.")
        }
      >
        <Button onClick={() => location.assign("/")}>{t("Open Trameo")}</Button>
      </AuthCard>
    );
  }
  if (code === "" || asked.isError) {
    const submit = (event: FormEvent) => {
      event.preventDefault();
      setCode(typed.trim());
    };
    return (
      <AuthCard title={title} intro={t("Enter the code the application shows.")}>
        <form className="flex flex-col gap-3.5" onSubmit={submit}>
          <Field label={t("Code")}>
            {(props) => (
              <Input
                {...props}
                required
                autoComplete="off"
                spellCheck={false}
                maxLength={20}
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
              />
            )}
          </Field>
          <FormError>{asked.isError ? asked.error.message : null}</FormError>
          <Button type="submit" variant="primary" className="justify-center">
            {t("Continue")}
          </Button>
        </form>
      </AuthCard>
    );
  }
  if (asked.isPending) return <AuthCard title={title}>{t("Loading…")}</AuthCard>;

  const answer = async (allow: boolean) => {
    setBusy(true);
    setError(null);
    const { error: refused } = await answerOf(
      api.POST("/api/v1/reading-list/connections/{code}", {
        params: { path: { code } },
        body: { allow },
      }),
    );
    setBusy(false);
    if (refused) setError(errorMessage(refused));
    else setAnswered(allow ? "allowed" : "refused");
  };

  return (
    <AuthCard
      title={title}
      intro={t("“{{name}}” asks to save web pages to your reading list, as {{account}}.", {
        name: asked.data.name,
        account: state.kind === "user" ? state.user.email : "",
      })}
    >
      <div className="flex flex-col gap-3.5">
        <p className="text-[12px] text-fg-muted">
          {t("Check that the application shows this code:")}
        </p>
        <p className="rounded-md border border-border py-2 text-center font-mono text-[20px] tracking-widest">
          {asked.data.code}
        </p>
        <p className="text-[12px] text-fg-muted">
          {t(
            "Allow it only if you have just asked for it yourself. It can only add pages to the list: it reads and changes nothing else.",
          )}
        </p>
        <p className="text-[12px] text-fg-faint">
          {t("You can disconnect it at any time in My account › API tokens.")}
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
