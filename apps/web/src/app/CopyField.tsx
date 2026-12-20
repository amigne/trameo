import { copyText } from "@trameo/blocks-core";
import { Button, FormError, Input } from "@trameo/ui";
import { Check, Copy } from "lucide-react";
import { useRef, useState } from "react";
import { t } from "./i18n.ts";

/** A value to hand over (a link, a password), with a copy button. */
export function CopyField({
  value,
  label,
  failedMessage,
  onCopied,
}: {
  value: string;
  label: string;
  failedMessage: string;
  onCopied?: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-center gap-2">
        <Input
          ref={field}
          readOnly
          value={value}
          aria-label={label}
          onFocus={(event) => event.currentTarget.select()}
          className="font-mono text-[12px]"
        />
        <Button
          onClick={async () => {
            if (await copyText(value)) {
              setFailed(false);
              setCopied(true);
              onCopied?.();
              setTimeout(() => setCopied(false), 2000);
            } else {
              // Both methods refused: the value is selected for the usual shortcut.
              setFailed(true);
              field.current?.focus();
              field.current?.select();
            }
          }}
        >
          {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
          {copied ? t("Copied") : t("Copy")}
        </Button>
      </div>
      <FormError>{failed ? failedMessage : null}</FormError>
    </div>
  );
}
