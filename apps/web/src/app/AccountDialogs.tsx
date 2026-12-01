/** Fenêtres du compte : profil et mot de passe, administration (comptes et invitations). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { DATE_FORMATS, type DateFormat, formatDateValue } from "@trameo/editor";
import { Button, Dialog, Field, FormError, Input, Select } from "@trameo/ui";
import { Check, Copy, Trash2 } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { api } from "./api.ts";
import { BackupsSection } from "./Backups.tsx";
import { dateFormatLabel, useDateSettings } from "./dates.ts";
import { invitationUrl } from "./navigation.ts";
import { errorMessage, type User, useSession, useUser } from "./session.tsx";
import { type Role, roleLabel, useWorkspace } from "./workspace.tsx";

const dateFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium" });

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3 border-t border-border pt-4 first:border-t-0 first:pt-0">
      <h3 className="text-[12px] font-semibold tracking-wide text-fg-faint uppercase">{title}</h3>
      {children}
    </section>
  );
}

export function AccountDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const user = useUser();
  const { refresh } = useSession();
  const [name, setName] = useState(user.name);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [profileError, setProfileError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordDone, setPasswordDone] = useState(false);

  const saveName = async (event: FormEvent) => {
    event.preventDefault();
    const { error } = await api.PATCH("/api/v1/me", { body: { name } });
    setProfileError(error ? errorMessage(error) : null);
    if (!error) await refresh();
  };
  const savePassword = async (event: FormEvent) => {
    event.preventDefault();
    setPasswordDone(false);
    const { error } = await api.POST("/api/v1/me/password", {
      body: { current_password: current, new_password: next },
    });
    setPasswordError(error ? errorMessage(error) : null);
    if (!error) {
      setCurrent("");
      setNext("");
      setPasswordDone(true);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Mon compte" description={user.email}>
      <div className="flex flex-col gap-5">
        <Section title="Profil">
          <form className="flex items-end gap-2" onSubmit={saveName}>
            <div className="flex-1">
              <Field label="Nom affiché">
                {(props) => (
                  <Input
                    {...props}
                    required
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                  />
                )}
              </Field>
            </div>
            <Button type="submit" disabled={name.trim() === user.name}>
              Enregistrer
            </Button>
          </form>
          <FormError>{profileError}</FormError>
        </Section>
        <DisplaySection />
        <Section title="Mot de passe">
          <form className="flex flex-col gap-3" onSubmit={savePassword}>
            <Field label="Mot de passe actuel">
              {(props) => (
                <Input
                  {...props}
                  type="password"
                  required
                  autoComplete="current-password"
                  value={current}
                  onChange={(event) => setCurrent(event.target.value)}
                />
              )}
            </Field>
            <Field
              label="Nouveau mot de passe"
              hint="Au moins 8 caractères. Vos autres appareils seront déconnectés."
            >
              {(props) => (
                <Input
                  {...props}
                  type="password"
                  required
                  minLength={8}
                  autoComplete="new-password"
                  value={next}
                  onChange={(event) => setNext(event.target.value)}
                />
              )}
            </Field>
            <FormError>{passwordError}</FormError>
            {passwordDone && (
              <p role="status" className="text-[12px] text-success">
                Mot de passe changé.
              </p>
            )}
            <div>
              <Button type="submit">Changer le mot de passe</Button>
            </div>
          </form>
        </Section>
      </div>
    </Dialog>
  );
}

/** Préférences d'affichage : elles ne changent que ce que voit ce compte. */
function DisplaySection() {
  const saved = useDateSettings();
  // Shown at once, before the session cache catches up (and while the server answers).
  const [pending, setPending] = useState<{ format?: DateFormat; relative?: boolean }>({});
  const settings = { ...saved, ...pending };
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);
  type SessionData = { user: User | null; setup_required: boolean };
  const save = async (preferences: { date_format?: DateFormat; relative_dates?: boolean }) => {
    // Affiché tout de suite (les pages ouvertes aussi), confirmé par le serveur ensuite.
    const previous = queryClient.getQueryData<SessionData>(["session"]);
    if (previous?.user) {
      queryClient.setQueryData<SessionData>(["session"], {
        ...previous,
        user: { ...previous.user, preferences: { ...previous.user.preferences, ...preferences } },
      });
    }
    setPending((prev) => ({
      ...prev,
      ...(preferences.date_format ? { format: preferences.date_format } : {}),
      ...(preferences.relative_dates !== undefined ? { relative: preferences.relative_dates } : {}),
    }));
    const request = ++latest.current;
    const { data, error } = await api.PATCH("/api/v1/me", { body: { preferences } });
    // A later change is on its way: its answer, not this one, is the current state.
    if (request !== latest.current) return;
    setPending({});
    setError(error ? errorMessage(error) : null);
    const current = queryClient.getQueryData<SessionData>(["session"]);
    if (data && current)
      queryClient.setQueryData<SessionData>(["session"], { ...current, user: data });
    else if (error) await queryClient.invalidateQueries({ queryKey: ["session"] });
  };
  const now = new Date();
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const example = formatDateValue(
    {
      kind: "date",
      year: tomorrow.getFullYear(),
      month: tomorrow.getMonth() + 1,
      day: tomorrow.getDate(),
    },
    settings,
    now,
  );
  return (
    <Section title="Affichage">
      <Field
        label="Format des dates"
        hint={`Les dates des pages s'affichent ainsi pour vous seulement. Demain : ${example}.`}
      >
        {(props) => (
          <Select
            {...props}
            value={settings.format}
            onChange={(event) => void save({ date_format: event.target.value as DateFormat })}
          >
            {DATE_FORMATS.map((format) => (
              <option key={format} value={format}>
                {dateFormatLabel[format]}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <label className="flex items-center gap-2 text-[13px]">
        <input
          type="checkbox"
          checked={settings.relative}
          onChange={(event) => void save({ relative_dates: event.target.checked })}
        />
        Dates proches en toutes lettres (« aujourd'hui », « demain », « dans 3 jours »)
      </label>
      <FormError>{error}</FormError>
    </Section>
  );
}

function CopyLink({ url }: { url: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="flex items-center gap-2">
      <Input
        readOnly
        value={url}
        aria-label="Lien d'invitation"
        onFocus={(event) => event.currentTarget.select()}
        className="font-mono text-[12px]"
      />
      <Button
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(url);
            setCopied(true);
            setTimeout(() => setCopied(false), 2000);
          } catch {
            // Presse-papiers refusé (HTTP simple) : le lien reste sélectionnable.
          }
        }}
      >
        {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
        {copied ? "Copié" : "Copier"}
      </Button>
    </div>
  );
}

export function AdminDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const { workspaces } = useWorkspace();
  const shared = workspaces.filter((w) => !w.personal && w.role === "owner");
  const users = useQuery({
    queryKey: ["admin", "users"],
    enabled: open,
    queryFn: async () => (await api.GET("/api/v1/users")).data ?? [],
  });
  const invitations = useQuery({
    queryKey: ["admin", "invitations"],
    enabled: open,
    queryFn: async () => (await api.GET("/api/v1/invitations")).data ?? [],
  });
  const [email, setEmail] = useState("");
  const [workspaceId, setWorkspaceId] = useState("");
  const [role, setRole] = useState<Role>("editor");
  const [created, setCreated] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/invitations", {
        body: { email: email.trim() || null, workspace_id: workspaceId || null, role },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    onSuccess: (data) => {
      setCreated(invitationUrl(data.token));
      setEmail("");
      setError(null);
      void queryClient.invalidateQueries({ queryKey: ["admin", "invitations"] });
    },
    onError: (e) => setError(e.message),
  });
  const revoke = useMutation({
    mutationFn: async (id: string) => {
      await api.DELETE("/api/v1/invitations/{invitation_id}", {
        params: { path: { invitation_id: id } },
      });
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin", "invitations"] }),
  });

  return (
    <Dialog
      open={open}
      onOpenChange={(value) => {
        onOpenChange(value);
        if (!value) setCreated(null);
      }}
      title="Administration"
      description="Sauvegardes, comptes de l'instance et invitations."
    >
      <div className="flex flex-col gap-5">
        <Section title="Sauvegardes">
          <BackupsSection open={open} />
        </Section>

        <Section title="Inviter quelqu'un">
          <form
            className="flex flex-col gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              create.mutate();
            }}
          >
            <Field
              label="Adresse e-mail"
              hint="Facultative : sans adresse, le lien sert à n'importe qui."
            >
              {(props) => (
                <Input
                  {...props}
                  type="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                />
              )}
            </Field>
            <div className="flex gap-2">
              <div className="flex-1">
                <Field label="Rejoindre l'espace">
                  {(props) => (
                    <Select
                      {...props}
                      value={workspaceId}
                      onChange={(event) => setWorkspaceId(event.target.value)}
                    >
                      <option value="">Aucun (espace personnel seulement)</option>
                      {shared.map((w) => (
                        <option key={w.id} value={w.id}>
                          {w.name}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              </div>
              {workspaceId && (
                <Field label="Rôle">
                  {(props) => (
                    <Select
                      {...props}
                      value={role}
                      onChange={(event) => setRole(event.target.value as Role)}
                    >
                      {(["editor", "commenter", "viewer", "owner"] as const).map((r) => (
                        <option key={r} value={r}>
                          {roleLabel[r]}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              )}
            </div>
            <FormError>{error}</FormError>
            <div>
              <Button type="submit" variant="primary" disabled={create.isPending}>
                Créer un lien d'invitation
              </Button>
            </div>
            {created && (
              <div className="flex flex-col gap-1.5 rounded-lg bg-accent-subtle p-3">
                <p className="text-[12px] text-fg-muted">
                  Transmettez ce lien à la personne invitée. Il sert une fois et expire dans 7 jours
                  ; il ne sera plus affiché.
                </p>
                <CopyLink url={created} />
              </div>
            )}
          </form>
        </Section>

        <Section title="Invitations en attente">
          {invitations.data?.length ? (
            <ul className="flex flex-col divide-y divide-border">
              {invitations.data.map((invitation) => (
                <li key={invitation.id} className="flex items-center gap-2 py-1.5">
                  <div className="min-w-0 flex-1">
                    <p className="truncate">{invitation.email ?? "Lien ouvert"}</p>
                    <p className="text-[12px] text-fg-faint">
                      {invitation.workspace_name
                        ? `${invitation.workspace_name} · ${roleLabel[invitation.role ?? "editor"]} · `
                        : ""}
                      expire le {dateFormat.format(new Date(invitation.expires_at))}
                    </p>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label="Annuler l'invitation"
                    title="Annuler l'invitation"
                    onClick={() => revoke.mutate(invitation.id)}
                  >
                    <Trash2 className="size-4" />
                  </Button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-fg-faint">Aucune.</p>
          )}
        </Section>

        <Section title="Comptes">
          <ul className="flex flex-col divide-y divide-border">
            {(users.data ?? []).map((u) => (
              <li key={u.id} className="flex items-center gap-2 py-1.5">
                <div className="min-w-0 flex-1">
                  <p className="truncate">{u.name}</p>
                  <p className="truncate text-[12px] text-fg-faint">{u.email}</p>
                </div>
                {u.is_admin && <span className="text-[12px] text-fg-muted">Administrateur</span>}
              </li>
            ))}
          </ul>
        </Section>
      </div>
    </Dialog>
  );
}
