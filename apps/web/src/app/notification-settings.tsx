/**
 * Notification settings of the account (ADR 0043): the channels (bell, e-mail, ntfy and
 * other services through Apprise, #221), what each
 * accepts per event type and severity, and the quiet hours. Changing them needs the
 * network.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { Button, Field, Input, Select } from "@trameo/ui";
import { AlertTriangle, Bell, Mail, Monitor, Plus, Radio, Smartphone, Webhook } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import {
  isPublicNtfy,
  NTFY_DEFAULT_SERVER,
  newSecret,
  ntfyUrl,
  parseHeaders,
} from "./notification-channels.ts";
import {
  currentSubscription,
  deviceName,
  endpointHash,
  pushSupported,
  subscribe,
  unsubscribe,
} from "./push.ts";
import { WatchedSection } from "./watches.tsx";

type Settings = Schemas["NotificationSettingsOut"];
type Channel = Schemas["NotificationChannelOut"];
type Severity = Schemas["NotificationPreferenceOut"]["severities"][number];
type EventType = Schemas["NotificationEventTypeOut"];

export const SETTINGS_KEY = ["notifications", "settings"] as const;

const SEVERITIES: Severity[] = ["low", "normal", "high", "urgent"];

/** The choices offered for a cell of the grid: all, from a severity up, or none. */
const LEVELS: { value: string; severities: Severity[]; label: () => string }[] = [
  { value: "all", severities: SEVERITIES, label: () => t("All") },
  {
    value: "normal",
    severities: ["normal", "high", "urgent"],
    label: () => t("Normal and above"),
  },
  { value: "high", severities: ["high", "urgent"], label: () => t("High and urgent") },
  { value: "urgent", severities: ["urgent"], label: () => t("Urgent only") },
  { value: "none", severities: [], label: () => t("No notifications") },
];

function levelOf(severities: Severity[]): string {
  const key = SEVERITIES.filter((s) => severities.includes(s)).join(",");
  return LEVELS.find((l) => l.severities.join(",") === key)?.value ?? "custom";
}

export function kindLabel(kind: string): string {
  if (kind === "bell") return t("Bell");
  if (kind === "email") return t("E-mail");
  if (kind === "apprise") return t("Push service");
  if (kind === "webhook") return t("Webhook");
  if (kind === "webpush") return t("Browser notifications");
  return kind;
}

function channelLabel(channel: { kind: string; name: string }): string {
  return channel.name || kindLabel(channel.kind);
}

function eventLabel(type: EventType): { label: string; description: string } {
  switch (type.id) {
    case "pages.review_due":
      return { label: t("Reviews due"), description: t("A page you review is due for review.") };
    case "pages.scratchpad_overdue":
      return {
        label: t("Scratchpad notes overdue"),
        description: t(
          "A scratchpad note has outlived its lifetime: delete it, move it or postpone it.",
        ),
      };
    case "pages.changed":
      return { label: t("Watched pages"), description: t("Someone changed a page you watch.") };
    case "comments.mention":
      return { label: t("Mentions"), description: t("Someone mentioned you in a comment.") };
    case "comments.reply":
      return {
        label: t("Replies"),
        description: t("A new comment in a thread you opened or wrote in."),
      };
    case "ai.key_order":
      return {
        label: t("AI key order"),
        description: t("An administrator changed the order in which AI keys are used."),
      };
    case "notifications.channel_failing":
      return {
        label: t("Failing channels"),
        description: t("One of your channels keeps failing."),
      };
    case "automations.notify":
      return {
        label: t("Automation messages"),
        description: t("A message sent by an automation."),
      };
    case "automations.failed":
      return {
        label: t("Automation failures"),
        description: t("An automation you are responsible for failed."),
      };
    case "automations.suspended":
      return {
        label: t("Suspended automations"),
        description: t("An automation of a workspace you manage was suspended."),
      };
    default:
      return { label: type.label, description: type.description };
  }
}

function useSettings() {
  return useQuery({
    queryKey: SETTINGS_KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/notifications/settings");
      if (error || !data) throw new Error("notification settings unavailable");
      return data;
    },
    retry: false,
  });
}

/** The endpoint hash of this browser's push subscription, once known. */
function useDeviceHash(): [string | null, () => void] {
  const [hash, setHash] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` asks for a new read.
  useEffect(() => {
    let live = true;
    void currentSubscription()
      .then((s) => (s ? endpointHash(s.endpoint) : null))
      .then((h) => {
        if (live) setHash(h);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [version]);
  return [hash, () => setVersion((v) => v + 1)];
}

export function NotificationsSection() {
  const query = useSettings();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [deviceHash, rereadDevice] = useDeviceHash();
  const settings = query.data;
  if (query.isError && !settings) {
    return (
      <p className="text-[13px] text-fg-muted">
        {t("Notification settings need the network. Try again when it is back.")}
      </p>
    );
  }
  if (!settings) return <p className="text-[13px] text-fg-faint">{t("Loading…")}</p>;

  const update = async (request: Promise<{ data?: Settings; error?: unknown }>) => {
    setError(null);
    const { data, error } = await request;
    if (error || !data) {
      setError(t("The change could not be saved."));
      return;
    }
    queryClient.setQueryData(SETTINGS_KEY, data);
  };

  return (
    <div className="flex flex-col gap-6">
      {error && (
        <p role="alert" className="text-[12px] text-danger">
          {error}
        </p>
      )}
      <section className="flex flex-col gap-2">
        <h3 className="text-[13px] font-medium">{t("Channels")}</h3>
        {settings.channels.map((channel) => (
          <ChannelRow
            key={channel.id}
            channel={channel}
            digest={settings.kinds.find((k) => k.id === channel.kind)?.supports_digest ?? false}
            thisDevice={deviceHash !== null && channel.settings?.endpoint_hash === deviceHash}
            onRemoved={rereadDevice}
          />
        ))}
        <ThisDevice settings={settings} deviceHash={deviceHash} onChange={rereadDevice} />
        <AddChannel settings={settings} />
      </section>
      <section className="flex flex-col gap-2">
        <h3 className="text-[13px] font-medium">{t("What you receive")}</h3>
        <p className="text-[12px] text-fg-faint">
          {t("For each kind of notification and each channel, choose the severities you accept.")}
        </p>
        <Grid
          settings={settings}
          onChange={(cell) =>
            void update(api.PUT("/api/v1/notifications/preferences", { body: { cells: [cell] } }))
          }
        />
      </section>
      <WatchedSection />
      <QuietHours
        settings={settings}
        onChange={(body) => void update(api.PUT("/api/v1/notifications/quiet-hours", { body }))}
      />
    </div>
  );
}

function ChannelRow({
  channel,
  digest,
  thisDevice,
  onRemoved,
}: {
  channel: Channel;
  digest: boolean;
  thisDevice: boolean;
  onRemoved: () => void;
}) {
  const queryClient = useQueryClient();
  const [test, setTest] = useState<{ ok: boolean; error?: string | null } | null>(null);
  const [editing, setEditing] = useState(false);
  const Icon =
    channel.kind === "bell"
      ? Bell
      : channel.kind === "email"
        ? Mail
        : channel.kind === "apprise"
          ? Smartphone
          : channel.kind === "webhook"
            ? Webhook
            : channel.kind === "webpush"
              ? Monitor
              : Radio;
  const added = !channel.builtin;
  const device = channel.kind === "webpush";
  const summary = typeof channel.settings?.summary === "string" ? channel.settings.summary : "";
  const titleOnly = channel.settings?.title_only === true;
  const signed = channel.settings?.signed === true;

  const patch = async (body: Schemas["NotificationChannelIn"]) => {
    await api.PATCH("/api/v1/notifications/channels/{channel_id}", {
      params: { path: { channel_id: channel.id } },
      body,
    });
    await queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
  };

  const remove = async () => {
    if (!window.confirm(t("Remove the channel “{{name}}”?", { name: channelLabel(channel) }))) {
      return;
    }
    await api.DELETE("/api/v1/notifications/channels/{channel_id}", {
      params: { path: { channel_id: channel.id } },
    });
    if (thisDevice) await unsubscribe().catch(() => undefined);
    await queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
    onRemoved();
  };

  const sendTest = async () => {
    setTest(null);
    const { data } = await api.POST("/api/v1/notifications/channels/{channel_id}/test", {
      params: { path: { channel_id: channel.id } },
      body: { severity: "normal" },
    });
    setTest(data ?? { ok: false, error: null });
    await queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
    await queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };

  return (
    <div className="flex flex-col gap-2 rounded-md border border-border p-3">
      <div className="flex items-center gap-2">
        <Icon className="size-4 shrink-0 text-fg-muted" aria-hidden />
        <span className="text-[13px] font-medium">{channelLabel(channel)}</span>
        {summary && <span className="truncate text-[12px] text-fg-faint">{summary}</span>}
        {signed && <span className="text-[12px] text-fg-faint">{t("signed")}</span>}
        {thisDevice && <span className="text-[12px] text-fg-muted">{t("this device")}</span>}
        {channel.kind !== "bell" && channel.available && (
          <label className="ml-auto flex items-center gap-1.5 text-[12px]">
            <input
              type="checkbox"
              checked={channel.enabled}
              onChange={(event) => void patch({ enabled: event.target.checked })}
            />
            {t("On")}
          </label>
        )}
      </div>
      {!channel.available ? (
        <p className="text-[12px] text-fg-faint">
          {channel.kind === "email"
            ? t("Not available: the server has no mail settings.")
            : t("Not available on this server.")}
        </p>
      ) : (
        <>
          {channel.failing_since && (
            <p className="flex items-start gap-1.5 text-[12px] text-danger">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              {t("This channel keeps failing: {{error}}", { error: channel.last_error ?? "" })}
            </p>
          )}
          {digest && (
            <div className="flex flex-wrap items-end gap-2">
              <div className="min-w-48 flex-1">
                <Field label={t("Delivery")}>
                  {(props) => (
                    <Select
                      {...props}
                      value={channel.delivery_mode}
                      onChange={(event) => void patch({ delivery_mode: event.target.value })}
                    >
                      <option value="immediate">{t("At once")}</option>
                      <option value="hourly">{t("Hourly digest")}</option>
                      <option value="daily">{t("Daily digest")}</option>
                    </Select>
                  )}
                </Field>
              </div>
              {channel.delivery_mode === "daily" && (
                <div className="w-28">
                  <Field label={t("At")}>
                    {(props) => (
                      <Input
                        {...props}
                        type="time"
                        value={channel.digest_time}
                        onChange={(event) =>
                          event.target.value && void patch({ digest_time: event.target.value })
                        }
                      />
                    )}
                  </Field>
                </div>
              )}
            </div>
          )}
          {digest && channel.delivery_mode !== "immediate" && (
            <p className="text-[12px] text-fg-faint">
              {t("Urgent notifications are still sent at once.")}
            </p>
          )}
          {added && !device && (
            <label className="flex items-center gap-2 text-[12px]">
              <input
                type="checkbox"
                checked={titleOnly}
                onChange={(event) => void patch({ settings: { title_only: event.target.checked } })}
              />
              {t("Title and link only")}
            </label>
          )}
          {editing && (
            <ChannelForm
              channel={channel}
              onDone={() => {
                setEditing(false);
                void queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
              }}
            />
          )}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="secondary" size="sm" onClick={() => void sendTest()}>
              {t("Send a test")}
            </Button>
            {added && !device && !editing && (
              <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(true)}>
                {t("Change")}
              </Button>
            )}
            {added && (
              <Button type="button" variant="ghost" size="sm" onClick={() => void remove()}>
                {t("Remove")}
              </Button>
            )}
            {test && (
              <span
                role="status"
                className={test.ok ? "text-[12px] text-fg-muted" : "text-[12px] text-danger"}
              >
                {test.ok
                  ? t("Sent.")
                  : t("Not sent: {{error}}", { error: test.error ?? t("unknown error") })}
              </span>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function refusal(code: string | undefined): string {
  switch (code) {
    case "notification_channel_unsupported_service":
      return t("This service is not supported.");
    case "notification_channel_invalid_url":
      return t("This address is not valid.");
    case "notification_channel_no_master_key":
      return t("The server cannot store the address: it has no secrets key.");
    case "notification_channel_invalid_headers":
      return t("Each line needs a name and a value.");
    case "notification_channel_invalid_secret":
      return t("This secret is not valid.");
    case "notification_channel_too_many_channels":
      return t("You have reached the maximum number of channels.");
    default:
      return t("The change could not be saved.");
  }
}

type Service = "ntfy" | "other" | "webhook";

/** Turns notifications on or off for this browser or installed app (Web Push). */
function ThisDevice({
  settings,
  deviceHash,
  onChange,
}: {
  settings: Settings;
  deviceHash: string | null;
  onChange: () => void;
}) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const kind = settings.kinds.find((k) => k.id === "webpush" && k.addable);
  if (!kind?.available) return null;
  const mine = settings.channels.some(
    (c) => c.kind === "webpush" && deviceHash !== null && c.settings?.endpoint_hash === deviceHash,
  );
  if (mine) return null;
  if (!pushSupported()) {
    return (
      <p className="text-[12px] text-fg-faint">
        {t(
          "This browser cannot receive notifications here: it needs a secure (https) address and support for push notifications.",
        )}
      </p>
    );
  }

  const enable = async () => {
    setBusy(true);
    setError(null);
    const { data } = await api.GET("/api/v1/notifications/push-key");
    const publicKey = data?.public_key;
    if (!publicKey) {
      setBusy(false);
      setError(t("Notifications on devices are not available on this server."));
      return;
    }
    const result = await subscribe(publicKey);
    if (!result.ok) {
      setBusy(false);
      setError(
        result.reason === "denied"
          ? t("Notifications are blocked for Trameo in this browser: allow them in its settings.")
          : t("This browser could not subscribe to notifications."),
      );
      return;
    }
    const saved = await api.POST("/api/v1/notifications/channels", {
      body: {
        kind: "webpush",
        name: deviceName(),
        delivery_mode: "immediate",
        settings: { ...result.keys },
      },
    });
    setBusy(false);
    if (saved.error) {
      setError(refusal((saved.error as { code?: string }).code));
      return;
    }
    await queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
    onChange();
  };

  return (
    <div className="flex flex-col gap-1">
      <div>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={busy}
          onClick={() => void enable()}
        >
          <Monitor className="size-3.5" aria-hidden />
          {t("Receive notifications on this device")}
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-[12px] text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

function AddChannel({ settings }: { settings: Settings }) {
  const [open, setOpen] = useState(false);
  const kinds = settings.kinds.filter((k) => k.addable && k.id !== "webpush");
  if (kinds.length === 0) return null;
  const available = kinds.filter((k) => k.available).map((k) => k.id);
  if (available.length === 0) {
    return (
      <p className="text-[12px] text-fg-faint">
        {t("Push services and webhooks are not available on this server.")}
      </p>
    );
  }
  if (!open) {
    return (
      <div>
        <Button type="button" variant="secondary" size="sm" onClick={() => setOpen(true)}>
          <Plus className="size-3.5" aria-hidden />
          {t("Add a channel")}
        </Button>
      </div>
    );
  }
  return <ChannelForm kinds={available} onDone={() => setOpen(false)} />;
}

/** Adds a channel, or gives an added one a new name or settings (secrets never shown again). */
function ChannelForm({
  channel,
  kinds = [],
  onDone,
}: {
  channel?: Channel;
  kinds?: string[];
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [service, setService] = useState<Service>(
    channel?.kind === "webhook" || (!channel && !kinds.includes("apprise")) ? "webhook" : "ntfy",
  );
  const [name, setName] = useState(channel?.name ?? "");
  const [server, setServer] = useState(NTFY_DEFAULT_SERVER);
  const [topic, setTopic] = useState("");
  const [token, setToken] = useState("");
  const [raw, setRaw] = useState("");
  const [headers, setHeaders] = useState("");
  const [secret, setSecret] = useState("");
  const [titleOnly, setTitleOnly] = useState(service !== "webhook");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const kind = service === "webhook" ? "webhook" : "apprise";
  const url = service === "ntfy" ? ntfyUrl({ server, topic, token }) : raw.trim() || null;
  // Changing an added channel: an empty address keeps the stored one.
  const keepsAddress = channel !== undefined && (service === "ntfy" ? !topic.trim() : !raw.trim());
  const parsedHeaders = parseHeaders(headers);
  const valid =
    (url !== null || keepsAddress) &&
    (channel !== undefined || name.trim() !== "") &&
    (service !== "webhook" || parsedHeaders !== null);

  const save = async () => {
    setBusy(true);
    setError(null);
    const settings: Record<string, unknown> = {};
    if (url && !keepsAddress) settings.url = url;
    if (service === "webhook") {
      if (headers.trim() || !channel) settings.headers = parsedHeaders ?? {};
      if (secret.trim() || !channel) settings.secret = secret.trim();
    }
    const result = channel
      ? await api.PATCH("/api/v1/notifications/channels/{channel_id}", {
          params: { path: { channel_id: channel.id } },
          body: { name: name.trim() || channel.name, settings },
        })
      : await api.POST("/api/v1/notifications/channels", {
          body: {
            kind,
            delivery_mode: "immediate",
            name: name.trim(),
            settings: { ...settings, title_only: titleOnly },
          },
        });
    setBusy(false);
    if (result.error) {
      setError(refusal((result.error as { code?: string }).code));
      return;
    }
    await queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
    onDone();
  };

  const unchanged = channel ? t("Unchanged") : undefined;
  return (
    <form
      className="flex flex-col gap-2 rounded-md border border-border p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid && !busy) void save();
      }}
    >
      <Field label={t("Name")}>
        {(props) => (
          <Input
            {...props}
            value={name}
            placeholder={service === "webhook" ? t("My automation tool") : t("My phone")}
            onChange={(event) => setName(event.target.value)}
          />
        )}
      </Field>
      {!channel && kinds.length > 0 && (
        <Field label={t("Service")}>
          {(props) => (
            <Select
              {...props}
              value={service}
              onChange={(event) => {
                const next = event.target.value as Service;
                setService(next);
                setTitleOnly(next !== "webhook");
              }}
            >
              {kinds.includes("apprise") && <option value="ntfy">ntfy</option>}
              {kinds.includes("apprise") && (
                <option value="other">{t("Other service (Apprise address)")}</option>
              )}
              {kinds.includes("webhook") && <option value="webhook">{t("Webhook")}</option>}
            </Select>
          )}
        </Field>
      )}
      {channel?.kind === "apprise" && (
        <Field label={t("Service")}>
          {(props) => (
            <Select
              {...props}
              value={service}
              onChange={(event) => setService(event.target.value === "other" ? "other" : "ntfy")}
            >
              <option value="ntfy">ntfy</option>
              <option value="other">{t("Other service (Apprise address)")}</option>
            </Select>
          )}
        </Field>
      )}
      {service === "ntfy" && (
        <>
          <Field label={t("Server")}>
            {(props) => (
              <Input
                {...props}
                value={server}
                onChange={(event) => setServer(event.target.value)}
              />
            )}
          </Field>
          <Field label={t("Topic")}>
            {(props) => (
              <Input
                {...props}
                value={topic}
                placeholder={unchanged ?? "trameo-ana-x7k2"}
                onChange={(event) => setTopic(event.target.value)}
              />
            )}
          </Field>
          <Field label={t("Access token (optional)")}>
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="off"
                value={token}
                placeholder="tk_…"
                onChange={(event) => setToken(event.target.value)}
              />
            )}
          </Field>
          {isPublicNtfy(server) && (
            <p className="text-[12px] text-fg-faint">
              {t(
                "On ntfy.sh, anyone who knows the topic can read it: choose a long topic that is hard to guess, and keep “Title and link only”.",
              )}
            </p>
          )}
        </>
      )}
      {service === "other" && (
        <Field label={t("Apprise address")}>
          {(props) => (
            <Input
              {...props}
              type="password"
              autoComplete="off"
              value={raw}
              placeholder={unchanged ?? "gotifys://gotify.example.org/token"}
              onChange={(event) => setRaw(event.target.value)}
            />
          )}
        </Field>
      )}
      {service === "webhook" && (
        <>
          <Field label={t("Address (URL)")}>
            {(props) => (
              <Input
                {...props}
                type="password"
                autoComplete="off"
                value={raw}
                placeholder={unchanged ?? "https://hooks.example.org/trameo"}
                onChange={(event) => setRaw(event.target.value)}
              />
            )}
          </Field>
          <Field label={t("Headers (optional), one “Name: value” per line")}>
            {(props) => (
              <textarea
                {...props}
                className="min-h-14 rounded-md border border-border bg-bg px-2 py-1 font-mono text-[12px]"
                autoComplete="off"
                value={headers}
                placeholder={unchanged ?? "Authorization: Bearer …"}
                onChange={(event) => setHeaders(event.target.value)}
              />
            )}
          </Field>
          {parsedHeaders === null && (
            <p className="text-[12px] text-danger">{t("Each line needs a name and a value.")}</p>
          )}
          <div className="flex items-end gap-2">
            <div className="flex-1">
              <Field label={t("Signing secret (optional)")}>
                {(props) => (
                  <Input
                    {...props}
                    autoComplete="off"
                    value={secret}
                    placeholder={unchanged}
                    onChange={(event) => setSecret(event.target.value)}
                  />
                )}
              </Field>
            </div>
            <Button type="button" variant="ghost" size="sm" onClick={() => setSecret(newSecret())}>
              {t("Generate")}
            </Button>
          </div>
          <p className="text-[12px] text-fg-faint">
            {t("Copy the secret now into the receiving service: it is not shown again.")}
          </p>
        </>
      )}
      {!channel && (
        <label className="flex items-center gap-2 text-[12px]">
          <input
            type="checkbox"
            checked={titleOnly}
            onChange={(event) => setTitleOnly(event.target.checked)}
          />
          {t("Title and link only")}
        </label>
      )}
      <p className="text-[12px] text-fg-faint">
        {t("The address is stored encrypted and is not shown again.")}
      </p>
      {error && (
        <p role="alert" className="text-[12px] text-danger">
          {error}
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={!valid || busy}>
          {channel ? t("Save") : t("Add")}
        </Button>
        <Button type="button" variant="ghost" size="sm" onClick={onDone}>
          {t("Cancel")}
        </Button>
      </div>
    </form>
  );
}

function Grid({
  settings,
  onChange,
}: {
  settings: Settings;
  onChange: (cell: Schemas["NotificationPreferenceIn"]) => void;
}) {
  const channels = settings.channels;
  const cell = (type: string, channel: string) =>
    settings.preferences.find((p) => p.event_type === type && p.channel_id === channel);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            <th className="py-1 pr-2 text-left text-[12px] font-medium text-fg-muted">
              {t("Notification")}
            </th>
            {channels.map((channel) => (
              <th
                key={channel.id}
                className="px-1 py-1 text-left text-[12px] font-medium text-fg-muted"
              >
                {channelLabel(channel)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {settings.event_types.map((type) => {
            const { label, description } = eventLabel(type);
            return (
              <tr key={type.id} className="border-t border-border align-top">
                <td className="py-2 pr-2">
                  <div>{label}</div>
                  <div className="text-[12px] text-fg-faint">{description}</div>
                </td>
                {channels.map((channel) => {
                  const current = cell(type.id, channel.id);
                  const locked = type.locked.includes(channel.kind);
                  const value = locked ? "all" : levelOf(current?.severities ?? []);
                  return (
                    <td key={channel.id} className="min-w-44 px-1 py-2">
                      <Select
                        aria-label={t("{{type}} on {{channel}}", {
                          type: label,
                          channel: channelLabel(channel),
                        })}
                        title={locked ? t("Always shown on the bell.") : undefined}
                        disabled={locked || !channel.available}
                        value={value}
                        onChange={(event) => {
                          const level = LEVELS.find((l) => l.value === event.target.value);
                          if (!level) return;
                          onChange({
                            event_type: type.id,
                            channel_id: channel.id,
                            severities: level.severities,
                          });
                        }}
                      >
                        {LEVELS.map((level) => (
                          <option key={level.value} value={level.value}>
                            {level.label()}
                          </option>
                        ))}
                        {value === "custom" && <option value="custom">{t("Custom")}</option>}
                      </Select>
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function QuietHours({
  settings,
  onChange,
}: {
  settings: Settings;
  onChange: (body: Schemas["QuietHoursIO"]) => void;
}) {
  const quiet = settings.quiet_hours;
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-[13px] font-medium">{t("Quiet hours")}</h3>
      <label className="flex items-center gap-2 text-[13px]">
        <input
          type="checkbox"
          checked={quiet.enabled}
          onChange={(event) => onChange({ ...quiet, enabled: event.target.checked })}
        />
        {t("Hold notifications during quiet hours, in your time zone")}
      </label>
      <p className="text-[12px] text-fg-faint">
        {t("They wait until the end of the quiet hours. The bell still shows them.")}
      </p>
      <div className="flex gap-2">
        <div className="w-28">
          <Field label={t("From")}>
            {(props) => (
              <Input
                {...props}
                type="time"
                disabled={!quiet.enabled}
                value={quiet.start}
                onChange={(event) =>
                  event.target.value && onChange({ ...quiet, start: event.target.value })
                }
              />
            )}
          </Field>
        </div>
        <div className="w-28">
          <Field label={t("To")}>
            {(props) => (
              <Input
                {...props}
                type="time"
                disabled={!quiet.enabled}
                value={quiet.end}
                onChange={(event) =>
                  event.target.value && onChange({ ...quiet, end: event.target.value })
                }
              />
            )}
          </Field>
        </div>
      </div>
      <label className="flex items-center gap-2 text-[13px]">
        <input
          type="checkbox"
          disabled={!quiet.enabled}
          checked={quiet.urgent}
          onChange={(event) => onChange({ ...quiet, urgent: event.target.checked })}
        />
        {t("Let urgent notifications through")}
      </label>
    </section>
  );
}
