/**
 * Notification settings of the account (ADR 0037): the channels (bell, e-mail), what each
 * accepts per event type and severity, and the quiet hours. Changing them needs the
 * network.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { Button, Field, Input, Select } from "@trameo/ui";
import { AlertTriangle, Bell, Mail, Radio } from "lucide-react";
import { useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";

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
  return kind;
}

function channelLabel(channel: { kind: string; name: string }): string {
  return channel.name || kindLabel(channel.kind);
}

function eventLabel(type: EventType): { label: string; description: string } {
  switch (type.id) {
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

export function NotificationsSection() {
  const query = useSettings();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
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
          />
        ))}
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
      <QuietHours
        settings={settings}
        onChange={(body) => void update(api.PUT("/api/v1/notifications/quiet-hours", { body }))}
      />
    </div>
  );
}

function ChannelRow({ channel, digest }: { channel: Channel; digest: boolean }) {
  const queryClient = useQueryClient();
  const [test, setTest] = useState<{ ok: boolean; error?: string | null } | null>(null);
  const Icon = channel.kind === "bell" ? Bell : channel.kind === "email" ? Mail : Radio;

  const patch = async (body: Schemas["NotificationChannelIn"]) => {
    await api.PATCH("/api/v1/notifications/channels/{channel_id}", {
      params: { path: { channel_id: channel.id } },
      body,
    });
    await queryClient.invalidateQueries({ queryKey: SETTINGS_KEY });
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
          {t("Not available: the server has no mail settings.")}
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
          <div className="flex items-center gap-2">
            <Button type="button" variant="secondary" size="sm" onClick={() => void sendTest()}>
              {t("Send a test")}
            </Button>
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
