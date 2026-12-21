/** A panel that takes an image by its button, a paste or a drop (#569): icons and covers. */
import { Button } from "@trameo/ui";
import { Upload } from "lucide-react";
import { type ClipboardEvent, type DragEvent, type ReactNode, useRef } from "react";
import { t } from "./i18n.ts";

export function ImageDropPanel({
  className,
  disabled,
  hint,
  inputLabel,
  onFile,
  children,
}: {
  className: string;
  disabled: boolean;
  /** Said under the button: what happens to the image. */
  hint: string;
  inputLabel: string;
  onFile: (file: File | undefined) => void;
  children?: ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: drop and paste of an image file
    <div
      className={className}
      onPaste={(event: ClipboardEvent) => {
        const file = [...event.clipboardData.files].find((f) => f.type.startsWith("image/"));
        if (file) {
          event.preventDefault();
          onFile(file);
        }
      }}
      onDragOver={(event: DragEvent) => event.preventDefault()}
      onDrop={(event: DragEvent) => {
        event.preventDefault();
        onFile(event.dataTransfer.files[0]);
      }}
    >
      <div className="flex flex-col gap-1.5">
        <Button
          size="sm"
          disabled={disabled}
          onClick={() => input.current?.click()}
          className="justify-center"
        >
          <Upload className="size-3.5" />
          {t("Upload an image")}
        </Button>
        <p className="text-center text-[12px] text-fg-faint">{hint}</p>
        <input
          ref={input}
          type="file"
          accept="image/*"
          hidden
          aria-label={inputLabel}
          onChange={(event) => onFile(event.target.files?.[0])}
        />
      </div>
      {children}
    </div>
  );
}
