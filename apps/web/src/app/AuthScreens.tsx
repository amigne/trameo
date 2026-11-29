/** Écrans hors de l'application : connexion, premier compte, invitation. */
import { useQuery } from "@tanstack/react-query";
import { Button, Field, FormError, Input } from "@trameo/ui";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { api } from "./api.ts";
import { navigate } from "./navigation.ts";
import { errorMessage, useSession } from "./session.tsx";

const MIN_PASSWORD = 8;

function AuthCard({
  title,
  intro,
  children,
}: {
  title: string;
  intro?: ReactNode;
  children: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} · Trameo`;
  }, [title]);
  return (
    <main className="flex min-h-full items-start justify-center overflow-y-auto bg-bg-subtle px-4 py-[12vh]">
      <div className="w-full max-w-[380px]">
        <div className="mb-6 flex items-center gap-2">
          <span className="grid size-7 place-items-center rounded-md bg-accent text-[14px] font-semibold text-accent-fg">
            T
          </span>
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
      await refresh();
    } catch {
      setError("Impossible de joindre le serveur.");
    } finally {
      setBusy(false);
    }
  };
  return { error, busy, submit };
}

function PasswordField({
  value,
  onChange,
  label = "Mot de passe",
  autoComplete,
}: {
  value: string;
  onChange: (value: string) => void;
  label?: string;
  autoComplete: string;
}) {
  return (
    <Field
      label={label}
      hint={autoComplete === "new-password" ? `Au moins ${MIN_PASSWORD} caractères.` : undefined}
    >
      {(props) => (
        <Input
          {...props}
          type="password"
          required
          minLength={autoComplete === "new-password" ? MIN_PASSWORD : undefined}
          autoComplete={autoComplete}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </Field>
  );
}

export function LoginScreen() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSubmit(() =>
    api.POST("/api/v1/auth/login", { body: { email, password } }),
  );
  return (
    <AuthCard title="Connexion">
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <Field label="Adresse e-mail">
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
        <PasswordField value={password} onChange={setPassword} autoComplete="current-password" />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {busy ? "Connexion…" : "Se connecter"}
        </Button>
        <p className="text-[12px] text-fg-faint">
          Mot de passe oublié : l'administrateur de l'instance peut le réinitialiser.
        </p>
      </form>
    </AuthCard>
  );
}

export function SetupScreen() {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { error, busy, submit } = useSubmit(() =>
    api.POST("/api/v1/auth/setup", { body: { setup_code: code, name, email, password } }),
  );
  return (
    <AuthCard
      title="Créer le compte administrateur"
      intro={
        <>
          Cette instance n'a encore aucun compte. Le code de configuration figure dans le journal du
          serveur (<code className="text-[12px]">docker compose logs api</code>).
        </>
      }
    >
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <Field label="Code de configuration" hint="Quatre groupes de quatre caractères.">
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
        <Field label="Votre nom">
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
        <Field label="Adresse e-mail">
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
        <PasswordField value={password} onChange={setPassword} autoComplete="new-password" />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {busy ? "Création…" : "Créer le compte"}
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
      if (error || !data) throw new Error(errorMessage(error, "Invitation invalide ou expirée."));
      return data;
    },
    retry: false,
  });
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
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
        title="Invitation"
        intro={`Vous êtes connecté en tant que ${state.user.name}. Déconnectez-vous pour créer un autre compte avec cette invitation.`}
      >
        <div className="flex gap-2">
          <Button onClick={() => navigate("/", { replace: true })}>Continuer</Button>
          <Button
            variant="ghost"
            onClick={async () => {
              await logout();
            }}
          >
            Se déconnecter
          </Button>
        </div>
      </AuthCard>
    );
  }
  if (preview.isPending) return <AuthCard title="Invitation">Chargement…</AuthCard>;
  if (preview.isError) {
    return (
      <AuthCard
        title="Invitation"
        intro="Ce lien n'est plus valable : il a déjà servi ou il a expiré."
      >
        <Button onClick={() => navigate("/", { replace: true })}>Aller à la connexion</Button>
      </AuthCard>
    );
  }
  const { inviter_name, workspace_name } = preview.data;
  return (
    <AuthCard
      title="Rejoindre Trameo"
      intro={
        workspace_name
          ? `${inviter_name} vous invite dans l'espace « ${workspace_name} ».`
          : `${inviter_name} vous invite à créer un compte.`
      }
    >
      <form className="flex flex-col gap-3.5" onSubmit={submit}>
        <Field label="Votre nom">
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
        <Field label="Adresse e-mail">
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
        <PasswordField value={password} onChange={setPassword} autoComplete="new-password" />
        <FormError>{error}</FormError>
        <Button type="submit" variant="primary" disabled={busy} className="mt-1 justify-center">
          {busy ? "Création…" : "Créer mon compte"}
        </Button>
      </form>
    </AuthCard>
  );
}
