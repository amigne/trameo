/**
 * Administration → PDF export (#2, ADR 0038): pages become PDFs through the browser's print
 * window, or are made by the server when its rendering service runs.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FormError } from "@trameo/ui";
import { useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";

const QUERY_KEY = ["admin", "pdf"];

export function PdfSettingsSection({ open }: { open: boolean }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Shown at once, before the server answers.
  const [pending, setPending] = useState<"browser" | "server" | null>(null);
  const settings = useQuery({
    queryKey: QUERY_KEY,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/admin/pdf");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    enabled: open,
    gcTime: 0,
  });

  const choose = async (mode: "browser" | "server") => {
    setBusy(true);
    setPending(mode);
    const { error } = await api.PUT("/api/v1/admin/pdf", { body: { mode } });
    setError(error ? errorMessage(error) : null);
    await queryClient.invalidateQueries({ queryKey: QUERY_KEY });
    await queryClient.invalidateQueries({ queryKey: ["instance"] });
    setPending(null);
    setBusy(false);
  };

  const data = settings.data;
  const mode = pending ?? data?.mode;
  if (!data) {
    return (
      <p className="text-[12px] text-fg-muted">
        {settings.isError ? settings.error.message : t("Loading…")}
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <p className="text-[12px] text-fg-muted">
        {t("How “Export as PDF”, in the menu of a page, makes the PDF.")}
      </p>
      <fieldset className="flex flex-col gap-2" disabled={busy}>
        <legend className="sr-only">{t("PDF export")}</legend>
        <label className="flex items-start gap-2 text-[13px]">
          <input
            type="radio"
            name="pdf-export"
            className="mt-1"
            checked={mode === "browser"}
            onChange={() => void choose("browser")}
          />
          <span>
            <span className="font-medium">{t("Print with the browser")}</span>
            <span className="block text-[12px] text-fg-muted">
              {t(
                "Opens the print window, where one chooses “Save as PDF”. Nothing runs on the server.",
              )}
            </span>
          </span>
        </label>
        <label className="flex items-start gap-2 text-[13px]">
          <input
            type="radio"
            name="pdf-export"
            className="mt-1"
            checked={mode === "server"}
            disabled={!data.renderer_available && data.mode !== "server"}
            onChange={() => void choose("server")}
          />
          <span>
            <span className="font-medium">{t("Made by the server")}</span>
            <span className="block text-[12px] text-fg-muted">
              {t("Downloads the PDF at once. Needs the rendering service of the server.")}
            </span>
          </span>
        </label>
      </fieldset>
      <p
        className={
          data.renderer_available ? "text-[12px] text-success" : "text-[12px] text-fg-muted"
        }
      >
        {data.renderer_available
          ? t("The rendering service answers.")
          : data.mode === "server"
            ? t("The rendering service does not answer: pages print with the browser meanwhile.")
            : t("The rendering service is not running on this server.")}
      </p>
      <FormError>{error}</FormError>
    </div>
  );
}
