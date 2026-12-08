/** A new password typed twice (#175): the form cannot be submitted while the two differ. */
import { Field, Input } from "@trameo/ui";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { t } from "./i18n.ts";
import { confirmationMismatch, showConfirmationMismatch } from "./password-confirm.ts";

export const MIN_PASSWORD = 8;

export function NewPasswordFields({
  password,
  confirmation,
  onPasswordChange,
  onConfirmationChange,
  label = t("Password"),
  hint = t("At least {{count}} characters.", { count: MIN_PASSWORD }),
}: {
  password: string;
  confirmation: string;
  onPasswordChange: (value: string) => void;
  onConfirmationChange: (value: string) => void;
  label?: string;
  hint?: ReactNode;
}) {
  const confirmRef = useRef<HTMLInputElement>(null);
  const [touched, setTouched] = useState(false);
  const mismatch = confirmationMismatch(password, confirmation);
  const message = t("The two passwords are different.");

  // The browser blocks the submission while the field is invalid.
  useEffect(() => {
    confirmRef.current?.setCustomValidity(mismatch ? message : "");
  }, [mismatch, message]);
  // Emptied after a successful change: start over without a message.
  useEffect(() => {
    if (confirmation === "") setTouched(false);
  }, [confirmation]);

  return (
    <>
      <Field label={label} hint={hint}>
        {(props) => (
          <Input
            {...props}
            type="password"
            required
            minLength={MIN_PASSWORD}
            autoComplete="new-password"
            value={password}
            onChange={(event) => onPasswordChange(event.target.value)}
          />
        )}
      </Field>
      <Field
        label={t("Confirm password")}
        error={showConfirmationMismatch(password, confirmation, touched) ? message : undefined}
      >
        {(props) => (
          <Input
            {...props}
            ref={confirmRef}
            type="password"
            required
            autoComplete="new-password"
            value={confirmation}
            onChange={(event) => onConfirmationChange(event.target.value)}
            onBlur={() => setTouched(true)}
            onInvalid={() => setTouched(true)}
          />
        )}
      </Field>
    </>
  );
}
