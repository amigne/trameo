/** Account windows (side tabs, #172): My account, and Administration of the instance. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  DATE_FORMATS,
  type DateFormat,
  formatDateValue,
  parseDateValue,
  todayValue,
} from "@trameo/editor";
import {
  currentFormats,
  dateTimeFormat,
  formatNumber,
  type HourCycle,
  LOCALE_NAMES,
  LOCALES,
  NUMBER_STYLES,
  type NumberStyle,
  useFormats,
} from "@trameo/i18n";
import {
  Button,
  Field,
  FormError,
  Input,
  Select,
  SettingsDialog,
  type SettingsGroup,
} from "@trameo/ui";
import {
  MAX_SCRATCHPAD_DAYS,
  PAGE_WIDTHS,
  type PageWidth,
  scratchpadDays,
} from "@trameo/workspace";
import {
  ArchiveRestore,
  Bell,
  DatabaseBackup,
  KeyRound,
  KeySquare,
  Languages,
  MailPlus,
  MonitorSmartphone,
  Plug,
  Printer,
  Puzzle,
  Sparkles,
  Trash2,
  UserRound,
  UsersRound,
  UserX,
} from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { AccountsSection } from "./AccountAdmin.tsx";
import { AiAccountSection, AiAdminSection } from "./ai-settings.tsx";
import { api, useInstance } from "./api.ts";
import { BackupsSection } from "./Backups.tsx";
import { AccountInBrowser } from "./browser-only.tsx";
import { CopyField } from "./CopyField.tsx";
import { DeleteAccount } from "./DeleteAccount.tsx";
import { DeletedWorkspacesSection, EmptyList } from "./DeletedWorkspaces.tsx";
import { useDateSettings } from "./dates.ts";
import { t, useAppT } from "./i18n.ts";
import { ModulesSection } from "./Modules.tsx";
import { NewPasswordFields } from "./NewPasswordFields.tsx";
import { native } from "./native.ts";
import { invitationUrl } from "./navigation.ts";
import { NotificationsSection } from "./notification-settings.tsx";
import { OAuthAdminSection } from "./OAuthAdmin.tsx";
import { PdfSettingsSection } from "./PdfSettings.tsx";
import { widthLabel } from "./page-width.tsx";
import { SessionsSection } from "./Sessions.tsx";
import { errorMessage, type User, useSession, useUser } from "./session.tsx";
import { AdminTokensSection, OwnTokensSection } from "./Tokens.tsx";
import { type Role, roleLabel, useWorkspace } from "./workspace.tsx";

const dateFormat = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { dateStyle: "medium" }).format(date),
};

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
  initialTab,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialTab?: string | undefined;
}) {
  const user = useUser();
  const { refresh } = useSession();
  const [name, setName] = useState(user.name);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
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
      setConfirmation("");
      setPasswordDone(true);
    }
  };

  const account: SettingsGroup = {
    label: t("Account"),
    tabs: [
      {
        id: "profile",
        label: t("Profile"),
        icon: <UserRound />,
        content: (
          <div className="flex flex-col gap-3">
            <form className="flex items-end gap-2" onSubmit={saveName}>
              <div className="flex-1">
                <Field label={t("Display name")}>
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
                {t("Save")}
              </Button>
            </form>
            <FormError>{profileError}</FormError>
          </div>
        ),
      },
      {
        id: "password",
        label: t("Password"),
        icon: <KeyRound />,
        content: native ? (
          <AccountInBrowser tab="password" />
        ) : (
          <form className="flex flex-col gap-3" onSubmit={savePassword}>
            <Field label={t("Current password")}>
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
            <NewPasswordFields
              password={next}
              confirmation={confirmation}
              onPasswordChange={setNext}
              onConfirmationChange={setConfirmation}
              label={t("New password")}
              hint={t(
                "At least 8 characters. Your other devices will be signed out and your API tokens revoked.",
              )}
            />
            <FormError>{passwordError}</FormError>
            {passwordDone && (
              <p role="status" className="text-[12px] text-success">
                {t("Password changed.")}
              </p>
            )}
            <div>
              <Button type="submit">{t("Change password")}</Button>
            </div>
          </form>
        ),
      },
      {
        id: "sessions",
        label: t("Devices"),
        icon: <MonitorSmartphone />,
        content: native ? <AccountInBrowser tab="sessions" /> : <SessionsSection />,
      },
      {
        id: "tokens",
        label: t("API tokens"),
        icon: <KeySquare />,
        content: native ? <AccountInBrowser tab="tokens" /> : <OwnTokensSection />,
      },
      {
        id: "delete",
        label: t("Delete my account"),
        icon: <UserX />,
        content: native ? <AccountInBrowser tab="delete" /> : <DeleteAccount />,
      },
    ],
  };
  const preferences: SettingsGroup = {
    label: t("Preferences"),
    tabs: [
      { id: "display", label: t("Display"), icon: <Languages />, content: <DisplaySection /> },
      {
        id: "notifications",
        label: t("Notifications"),
        icon: <Bell />,
        content: <NotificationsSection />,
      },
      { id: "ai", label: t("AI assistant"), icon: <Sparkles />, content: <AiAccountSection /> },
    ],
  };

  return (
    <SettingsDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("My account")}
      description={user.email}
      groups={[account, preferences]}
      initialTab={initialTab}
    />
  );
}

type Preferences = NonNullable<User["preferences"]>;

/** Display preferences: they change only what this account sees (#6, ADR 0027). */
function DisplaySection() {
  const t = useAppT();
  const saved = useDateSettings();
  const user = useUser();
  const formats = useFormats();
  const instance = useInstance().data;
  // Shown at once, before the session cache catches up (and while the server answers).
  const [pending, setPending] = useState<{ format?: DateFormat; relative?: boolean }>({});
  const settings = { ...saved, ...pending };
  const prefs: Partial<Preferences> = user.preferences ?? {};
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);
  type SessionData = { user: User | null; setup_required: boolean };
  const save = async (preferences: Partial<Preferences>) => {
    // Shown at once (open pages too), confirmed by the server afterwards.
    const previous = queryClient.getQueryData<SessionData>(["session"]);
    if (previous?.user) {
      queryClient.setQueryData<SessionData>(["session"], {
        ...previous,
        user: {
          ...previous.user,
          preferences: { ...previous.user.preferences, ...preferences } as Preferences,
        },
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
  const tomorrow = todayValue(new Date(now.getTime() + 86_400_000));
  const tomorrowValue = parseDateValue(tomorrow);
  const example = tomorrowValue ? formatDateValue(tomorrowValue, settings, now) : tomorrow;
  const sample = parseDateValue("2026-09-03");
  const zones = timeZones();
  const timeExample = (hourCycle: HourCycle | null) =>
    dateTimeFormat({ ...formats, hourCycle }, { timeStyle: "short" }).format(
      Date.UTC(2026, 8, 3, 15, 30),
    );
  const auto = (value: string | null | undefined) => (value == null ? "" : value);
  return (
    <div className="flex flex-col gap-3">
      <Field
        label={t("Language and region")}
        hint={t("The region gives the default formats of dates, times and numbers.")}
      >
        {(props) => (
          <Select
            {...props}
            value={auto(prefs.locale)}
            onChange={(event) =>
              void save({ locale: (event.target.value || null) as Preferences["locale"] })
            }
          >
            <option value="">
              {t("Automatic ({{name}})", { name: LOCALE_NAMES[formats.locale] })}
            </option>
            {LOCALES.map((locale) => (
              <option key={locale} value={locale}>
                {LOCALE_NAMES[locale]}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label={t("Time zone")}>
        {(props) => (
          <Select
            {...props}
            value={auto(prefs.time_zone)}
            onChange={(event) => void save({ time_zone: event.target.value || null })}
          >
            <option value="">
              {t("The instance's ({{zone}})", { zone: instance?.time_zone ?? formats.timeZone })}
            </option>
            {zones.map((zone) => (
              <option key={zone} value={zone}>
                {zone.replaceAll("_", " ")}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field
        label={t("Date format")}
        hint={t("Dates in pages look like this for you only. Tomorrow: {{example}}.", {
          example,
        })}
      >
        {(props) => (
          <Select
            {...props}
            value={settings.format}
            onChange={(event) => void save({ date_format: event.target.value as DateFormat })}
          >
            {DATE_FORMATS.map((format) => (
              <option key={format} value={format}>
                {sample
                  ? formatDateValue(sample, { format, relative: false }, now, {
                      ...formats,
                      timeZone: "UTC",
                    })
                  : format}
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
        {t("Near dates in words (“today”, “tomorrow”, “in 3 days”)")}
      </label>
      <Field label={t("Time")}>
        {(props) => (
          <Select
            {...props}
            value={auto(prefs.hour_cycle)}
            onChange={(event) =>
              void save({ hour_cycle: (event.target.value || null) as HourCycle | null })
            }
          >
            <option value="">
              {t("The region's ({{example}})", { example: timeExample(null) })}
            </option>
            <option value="h23">
              {t("24-hour ({{example}})", { example: timeExample("h23") })}
            </option>
            <option value="h12">
              {t("12-hour ({{example}})", { example: timeExample("h12") })}
            </option>
          </Select>
        )}
      </Field>
      <Field label={t("Numbers")}>
        {(props) => (
          <Select
            {...props}
            value={auto(prefs.number_format)}
            onChange={(event) =>
              void save({ number_format: (event.target.value || null) as NumberStyle | null })
            }
          >
            <option value="">
              {t("The region's ({{example}})", {
                example: formatNumber(1234.5, { ...formats, numberStyle: null }),
              })}
            </option>
            {NUMBER_STYLES.map((style) => (
              <option key={style} value={style}>
                {formatNumber(1234.5, { ...formats, numberStyle: style })}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field
        label={t("Lifetime of a scratchpad note")}
        hint={t("Reminders start once a note outlives it.")}
      >
        {(props) => (
          <Select
            {...props}
            value={scratchpadDays(prefs.scratchpad_days)}
            onChange={(event) => void save({ scratchpad_days: Number(event.target.value) })}
          >
            {Array.from({ length: MAX_SCRATCHPAD_DAYS }, (_, i) => i + 1).map((n) => (
              <option key={n} value={n}>
                {t("{{count}} days", { count: n })}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-[13px] font-medium">{t("Width of new pages")}</legend>
        {(
          [
            ["journal_width", t("Journal")],
            ["scratchpad_width", t("Scratchpad")],
            ["reading_list_width", t("Reading list")],
          ] as const
        ).map(([key, label]) => (
          <Field key={key} label={label}>
            {(props) => (
              <Select
                {...props}
                value={prefs[key] ?? ""}
                onChange={(event) =>
                  void save({ [key]: (event.target.value || null) as PageWidth | null })
                }
              >
                <option value="">{t("Same as the personal workspace")}</option>
                {PAGE_WIDTHS.map((width) => (
                  <option key={width} value={width}>
                    {widthLabel[width]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        ))}
      </fieldset>
      <FormError>{error}</FormError>
    </div>
  );
}

/** IANA zones the browser knows, or the current one alone. */
function timeZones(): string[] {
  try {
    return Intl.supportedValuesOf("timeZone");
  } catch {
    return [currentFormats().timeZone];
  }
}

export function AdminDialog({
  open,
  onOpenChange,
  initialTab,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialTab?: string | undefined;
}) {
  const queryClient = useQueryClient();
  const { workspaces } = useWorkspace();
  const shared = workspaces.filter((w) => !w.personal && w.role === "owner");
  const invitations = useQuery({
    queryKey: ["admin", "invitations"],
    enabled: open,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/invitations");
      if (!data) throw new Error(errorMessage(error));
      return data;
    },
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

  const instanceGroup: SettingsGroup = {
    label: t("Instance"),
    tabs: [
      {
        id: "backups",
        label: t("Backups"),
        icon: <DatabaseBackup />,
        content: <BackupsSection open={open} />,
      },
      {
        id: "modules",
        label: t("Modules"),
        icon: <Puzzle />,
        content: <ModulesSection open={open} />,
      },
      {
        id: "ai",
        label: t("AI assistant"),
        icon: <Sparkles />,
        content: <AiAdminSection open={open} />,
      },
      {
        id: "pdf",
        label: t("PDF export"),
        icon: <Printer />,
        content: <PdfSettingsSection open={open} />,
      },
    ],
  };
  const people: SettingsGroup = {
    label: t("People"),
    tabs: [
      {
        id: "invitations",
        label: t("Invitations"),
        icon: <MailPlus />,
        content: (
          <>
            <Section title={t("Invite someone")}>
              <form
                className="flex flex-col gap-3"
                onSubmit={(event) => {
                  event.preventDefault();
                  create.mutate();
                }}
              >
                <Field
                  label={t("Email address")}
                  hint={t("Optional: without an address, anyone can use the link.")}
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
                    <Field label={t("Join the workspace")}>
                      {(props) => (
                        <Select
                          {...props}
                          value={workspaceId}
                          onChange={(event) => setWorkspaceId(event.target.value)}
                        >
                          <option value="">{t("None (personal workspace only)")}</option>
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
                    <Field label={t("Role")}>
                      {(props) => (
                        <Select
                          {...props}
                          value={role}
                          onChange={(event) => setRole(event.target.value as Role)}
                        >
                          {(["editor", "viewer", "owner"] as const).map((r) => (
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
                    {t("Create an invitation link")}
                  </Button>
                </div>
                {created && (
                  <div className="flex flex-col gap-1.5 rounded-lg bg-accent-subtle p-3">
                    <p className="text-[12px] text-fg-muted">
                      {t(
                        "Send this link to the person you invite. It works once and expires in 7 days; it will not be shown again.",
                      )}
                    </p>
                    <CopyField
                      value={created}
                      label={t("Invitation link")}
                      failedMessage={t("Copy failed: select the link and press Ctrl+C (⌘C).")}
                    />
                  </div>
                )}
              </form>
            </Section>

            <Section title={t("Pending invitations")}>
              {invitations.data?.length ? (
                <ul className="flex flex-col divide-y divide-border">
                  {invitations.data.map((invitation) => (
                    <li key={invitation.id} className="flex items-center gap-2 py-1.5">
                      <div className="min-w-0 flex-1">
                        <p className="truncate">{invitation.email ?? t("Open link")}</p>
                        <p className="text-[12px] text-fg-faint">
                          {invitation.workspace_name
                            ? `${invitation.workspace_name} · ${roleLabel[invitation.role ?? "editor"]} · `
                            : ""}
                          {t("expires on {{date}}", {
                            date: dateFormat.format(new Date(invitation.expires_at)),
                          })}
                        </p>
                      </div>
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={t("Cancel the invitation")}
                        title={t("Cancel the invitation")}
                        onClick={() => revoke.mutate(invitation.id)}
                      >
                        <Trash2 className="size-4" />
                      </Button>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyList failed={invitations.isError} pending={invitations.isPending} />
              )}
            </Section>
          </>
        ),
      },
      {
        id: "accounts",
        label: t("Accounts"),
        icon: <UsersRound />,
        content: <AccountsSection open={open} />,
      },
      {
        id: "tokens",
        label: t("API tokens"),
        icon: <KeySquare />,
        content: <AdminTokensSection open={open} />,
      },
      {
        id: "oauth",
        label: t("Connected applications"),
        icon: <Plug />,
        content: <OAuthAdminSection open={open} />,
      },
    ],
  };
  const workspacesGroup: SettingsGroup = {
    label: t("Workspaces"),
    tabs: [
      {
        id: "deleted-workspaces",
        label: t("Deleted workspaces"),
        icon: <ArchiveRestore />,
        content: <DeletedWorkspacesSection open={open} />,
      },
    ],
  };

  return (
    <SettingsDialog
      open={open}
      onOpenChange={(value) => {
        onOpenChange(value);
        if (!value) setCreated(null);
      }}
      title={t("Administration")}
      groups={[instanceGroup, people, workspacesGroup]}
      initialTab={initialTab}
    />
  );
}
