/** Screens outside the application: sign-in, first account, invitation, new password. */
import { useQuery } from "@tanstack/react-query";
import { Button, Field, FormError, Input } from "@trameo/ui";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { loadExtensions } from "../extensions.ts";
import { api } from "./api.ts";
import { FirstWeave, ThreadMark } from "./flourish.tsx";
import { t } from "./i18n.ts";
import { NewPasswordFields } from "./NewPasswordFields.tsx";
import { connectNative, native } from "./native.ts";
import { navigate } from "./navigation.ts";
import { errorMessage, forgetDevice, useSession, waitingAccount } from "./session.tsx";

export function AuthCard({
  title,
  intro,
  pullable = false,
  children,
}: {
  title: string;
  intro?: ReactNode;
  pullable?: boolean;
  children: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} · Trameo`;
  }, [title]);
  return (
    <main className="flex min-h-full items-start justify-center overflow-y-auto bg-bg-subtle px-4 py-[12vh]">
      <div className="w-full max-w-[380px]">
        <div className="mb-6 flex items-center gap-2">
          <ThreadMark pullable={pullable} />
          <span className="text-[15px] font-semibold">Trameo</span>
        </div>
        <div className="rounded-xl border border-border bg-bg p-6 shadow-pop">
          <h1 className="text-[18px] font-semibold tracking-tight">{title}</h1>
          {intro && <div className="mt-1.5 text-[13px] text-fg-muted">{intro}</div>}
          <div className="mt-5">{children}</div>
        </div>
      </div>
    </main>
  );
}

function useSubmit(action: () => Promise<{ error?: unknown } | undefined>) {
  const { refresh } = useSession();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const result = await action();
      if (result?.error) {
        setError(errorMessage(result.error));
        return;
      }
      if (location.pathname.startsWith("/invitation/")) navigate("/", { replace: true });
      // Modules limited to some workspaces are listed only to their members (#362).
      await loadExtensions();
      await refresh();
    } catch {
      setError(t("Cannot reach the server."));
    } finally {
      setBusy(false);
    }
  };
  return { error, busy, submit };
}

/** A password already known (sign-in, temporary password); new ones use `NewPasswordFields`. */
function PasswordField({
  value,
  onChange,
  label = t("Password"),
}: {
  value: string;
  onChange: (value: string) => void;
  label?: string;
}) {
  return (
    <Field label={label}>
      {(props) => (
        <Input
          {...props}
          type="password"
          required
          autoComplete="current-password"
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Field>
  );
}

/** Changes made offline before the session ended (#860): kept for the same account. */
function WaitingChanges() {
  const [name, setName] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  useEffect(() => {
    let active = true;
    void waitingAccount().then((found) => {
      if (active) setName(found);
    });
    return () => {
      active = false;
    };
  }, []);
  if (name === null) return null;
  const erase = async () => {
    await forgetDevice();
    setName(null);
  };
  return (
    <section
      aria-label={t("Changes not sent")}
      className="mb-4 rounded-lg border border-border bg-bg-subtle p-3 text-[13px]"
    >
      <p>
        {t(
          "This device holds changes of {{name}} that were not sent. Sign in with this account to send them. They are erased if another account signs in.",
          { name },
        )}
      </p>
      <div className="mt-2 flex justify-end gap-2">
        {confirming ? (
          <>
            <Button onClick={() => setConfirming(false)}>{t("Cancel")}</Button>
            <Button variant="primary" onClick={() => void erase()}>
              {t("Erase for good")}
            </Button>
          </>
        ) : (
          <Button onClick={() => setConfirming(true)}>{t("Erase these changes")}</Button>
        )}
      </div>
    </section>
  );
}

export function LoginScreen() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSubmit(() =>
    api.POST("/api/v1/auth/login", { body: { email, password } }),
  );
  return (
    <AuthCard title={t("Sign-in")}>
      <WaitingChanges />
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <Field label={t("Email address")}>
          {(props) => (
            <Input
              {...props}
              type="email"
              required
              autoFocus
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          )}
        </Field>
        <PasswordField value={password} onChange={setPassword} />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {busy ? t("Signing in…") : t("Sign in")}
        </Button>
        <p className="text-[12px] text-fg-faint">
          {t("Forgot your password: the administrator of the instance can reset it.")}
        </p>
      </form>
    </AuthCard>
  );
}

/**
 * Sign-in of a native client (ADR 0041): the server comes first, then the account. The
 * application keeps a token for this device; signing out revokes it.
 */
export function ConnectScreen() {
  const [address, setAddress] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSubmit(() => connectNative(address, email, password));
  return (
    <AuthCard
      title={t("Connect to a server")}
      intro={t("The address of your Trameo instance.")}
      pullable={native?.platform === "android"}
    >
      <FirstWeave />
      <WaitingChanges />
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <Field label={t("Server address")}>
          {(props) => (
            <Input
              {...props}
              required
              autoFocus
              inputMode="url"
              autoComplete="url"
              placeholder="notes.example.org"
              value={address}
              onChange={(event) => setAddress(event.target.value)}
            />
          )}
        </Field>
        <Field label={t("Email address")}>
          {(props) => (
            <Input
              {...props}
              type="email"
              required
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          )}
        </Field>
        <PasswordField value={password} onChange={setPassword} />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {busy ? t("Signing in…") : t("Sign in")}
        </Button>
        <p className="text-[12px] text-fg-faint">
          {t("New account or forgotten password: ask the administrator of the instance.")}
        </p>
      </form>
    </AuthCard>
  );
}

/** Signed in with a temporary password from the administrator: a new one first (#127). */
export function PasswordChangeScreen() {
  const { logout } = useSession();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const { error, busy, submit } = useSubmit(() =>
    api.POST("/api/v1/me/password", {
      body: { current_password: current, new_password: next },
    }),
  );
  return (
    <AuthCard
      title={t("Choose a new password")}
      intro={t(
        "You signed in with a temporary password from the administrator. Choose your own to go on.",
      )}
    >
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <PasswordField value={current} onChange={setCurrent} label={t("Temporary password")} />
        <NewPasswordFields
          password={next}
          confirmation={confirmation}
          onPasswordChange={setNext}
          onConfirmationChange={setConfirmation}
          label={t("New password")}
        />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {t("Change password")}
        </Button>
        <Button
          type="button"
          variant="ghost"
          onClick={() => void logout()}
          className="justify-center"
        >
          {t("Sign out")}
        </Button>
      </form>
    </AuthCard>
  );
}

export function SetupScreen() {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const { error, busy, submit } = useSubmit(() =>
    api.POST("/api/v1/auth/setup", { body: { setup_code: code, name, email, password } }),
  );
  return (
    <AuthCard
      title={t("Create the administrator account")}
      intro={
        <>
          {t("This instance has no account yet. The setup code is in the server log (")}
          <code className="text-[12px]">docker compose logs api</code>).
        </>
      }
    >
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <Field label={t("Setup code")} hint={t("Four groups of four characters.")}>
          {(props) => (
            <Input
              {...props}
              required
              autoFocus
              autoComplete="off"
              spellCheck={false}
              placeholder="XXXX-XXXX-XXXX-XXXX"
              className="font-mono uppercase"
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
          )}
        </Field>
        <Field label={t("Your name")}>
          {(props) => (
            <Input
              {...props}
              required
              autoComplete="name"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          )}
        </Field>
        <Field label={t("Email address")}>
          {(props) => (
            <Input
              {...props}
              type="email"
              required
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          )}
        </Field>
        <NewPasswordFields
          password={password}
          confirmation={confirmation}
          onPasswordChange={setPassword}
          onConfirmationChange={setConfirmation}
        />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {busy ? t("Creating…") : t("Create the account")}
        </Button>
      </form>
    </AuthCard>
  );
}

export function InvitationScreen({ token }: { token: string }) {
  const { state, logout } = useSession();
  const preview = useQuery({
    queryKey: ["invitation", token],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/invitations/token/{token}", {
        params: { path: { token } },
      });
      if (error || !data) throw new Error(errorMessage(error, t("Invalid or expired invitation.")));
      return data;
    },
    retry: false,
  });
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const fixedEmail = preview.data?.email ?? null;
  const { error, busy, submit } = useSubmit(() =>
    api.POST("/api/v1/invitations/token/{token}/accept", {
      params: { path: { token } },
      body: { name, password, email: fixedEmail ? null : email },
    }),
  );

  if (state.kind === "user") {
    return (
      <AuthCard
        title={t("Invitation")}
        intro={t(
          "You are signed in as {{name}}. Sign out to create another account with this invitation.",
          { name: state.user.name },
        )}
      >
        <div className="flex gap-2">
          <Button onClick={() => navigate("/", { replace: true })}>{t("Continue")}</Button>
          <Button
            variant="ghost"
            onClick={async () => {
              await logout();
            }}
          >
            {t("Sign out")}
          </Button>
        </div>
      </AuthCard>
    );
  }
  if (preview.isPending) return <AuthCard title={t("Invitation")}>{t("Loading…")}</AuthCard>;
  if (preview.isError) {
    return (
      <AuthCard
        title={t("Invitation")}
        intro={t("This link is no longer valid: it has already been used or it has expired.")}
      >
        <Button onClick={() => navigate("/", { replace: true })}>{t("Go to sign in")}</Button>
      </AuthCard>
    );
  }
  const { inviter_name, workspace_name } = preview.data;
  return (
    <AuthCard
      title={t("Join Trameo")}
      intro={
        workspace_name
          ? t("{{inviter}} invites you to the workspace “{{workspace}}”.", {
              inviter: inviter_name,
              workspace: workspace_name,
            })
          : t("{{inviter}} invites you to create an account.", { inviter: inviter_name })
      }
    >
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <Field label={t("Your name")}>
          {(props) => (
            <Input
              {...props}
              required
              autoFocus
              autoComplete="name"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          )}
        </Field>
        <Field label={t("Email address")}>
          {(props) => (
            <Input
              {...props}
              type="email"
              required
              autoComplete="username"
              value={fixedEmail ?? email}
              readOnly={fixedEmail !== null}
              onChange={(event) => setEmail(event.target.value)}
            />
          )}
        </Field>
        <NewPasswordFields
          password={password}
          confirmation={confirmation}
          onPasswordChange={setPassword}
          onConfirmationChange={setConfirmation}
        />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {busy ? t("Creating…") : t("Create my account")}
        </Button>
      </form>
    </AuthCard>
  );
}
