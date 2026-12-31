/**
 * Open sessions of one's own account (#148), in "My account": each device signed in, when
 * it signed in and when it was last used; the other ones can be signed out.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { currentFormats, dateTimeFormat, relativeTimeFormat, useFormats } from "@trameo/i18n";
import { Button, FormError } from "@trameo/ui";
import { LogOut, Monitor, Smartphone } from "lucide-react";
import { useState } from "react";
import { answered, api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";
import { describeDevice } from "./session-device.ts";

const QUERY_KEY = ["me", "sessions"];

function deviceLabel(userAgent: string | null | undefined): string {
  const { browser, system } = describeDevice(userAgent);
  if (browser && system) return t("{{browser}} on {{system}}", { browser, system });
  return browser ?? system ?? t("Unknown device");
}

function formatWhen(iso: string, now: number): string {
  const formats = currentFormats();
  const ms = Date.parse(iso);
  const minutes = Math.round((now - ms) / 60_000);
  if (minutes < 60) return t("within the last hour");
  if (minutes < 24 * 60)
    return relativeTimeFormat(formats).format(-Math.round(minutes / 60), "hour");
  return dateTimeFormat(formats, { dateStyle: "medium" }).format(ms);
}

export function SessionsSection() {
  useFormats();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const sessions = useQuery({
    queryKey: QUERY_KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/me/sessions");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    gcTime: 0,
  });

  const signOut = async (id: string | null) => {
    setBusy(true);
    const { error } =
      id === null
        ? await answered(api.DELETE("/api/v1/me/sessions"))
        : await answered(
            api.DELETE("/api/v1/me/sessions/{session_id}", {
              params: { path: { session_id: id } },
            }),
          );
    setBusy(false);
    setError(error ? errorMessage(error) : null);
    await queryClient.invalidateQueries({ queryKey: QUERY_KEY });
  };

  const list = sessions.data;
  if (!list) {
    return (
      <p className="text-[12px] text-fg-muted">
        {sessions.isError ? sessions.error.message : t("Loading…")}
      </p>
    );
  }
  const now = Date.now();
  const others = list.filter((s) => !s.current).length;
  const signedIn = dateTimeFormat(currentFormats(), { dateStyle: "medium" });
  return (
    <div className="flex flex-col gap-3">
      <p className="text-[12px] text-fg-muted">
        {t("The devices where you are signed in. Sign out the ones you no longer use.")}
      </p>
      <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
        {list.map((session) => {
          const Icon = describeDevice(session.user_agent).mobile ? Smartphone : Monitor;
          return (
            <li key={session.id} className="flex items-center gap-3 px-3 py-2">
              <Icon className="size-4 shrink-0 text-fg-muted" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="truncate text-[13px] font-medium">
                  {deviceLabel(session.user_agent)}
                  {session.current && (
                    <span className="ms-2 rounded bg-accent-subtle px-1.5 py-0.5 text-[11px] font-normal text-accent">
                      {t("This device")}
                    </span>
                  )}
                </p>
                <p className="text-[12px] text-fg-muted">
                  {t("Signed in on {{date}} · last used {{when}}", {
                    date: signedIn.format(Date.parse(session.signed_in_at)),
                    when: formatWhen(session.last_seen_at, now),
                  })}
                </p>
              </div>
              {!session.current && (
                <Button
                  variant="ghost"
                  disabled={busy}
                  onClick={() => void signOut(session.id)}
                  aria-label={t("Sign out {{device}}", {
                    device: deviceLabel(session.user_agent),
                  })}
                >
                  {t("Sign out device")}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      <FormError>{error}</FormError>
      {others > 0 && (
        <div>
          <Button disabled={busy} onClick={() => void signOut(null)}>
            <LogOut className="size-4" />
            {t("Sign out all other devices")}
          </Button>
        </div>
      )}
    </div>
  );
}
