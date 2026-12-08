/** Confirmation of a new password (#175): when the two values differ, and when to say so. */

/** The confirmation is filled in and differs from the password: the form cannot be submitted. */
export function confirmationMismatch(password: string, confirmation: string): boolean {
  return confirmation !== "" && confirmation !== password;
}

/**
 * Show the mismatch message: not while the confirmation is still being typed as a start
 * of the password, but as soon as it goes wrong, or once the person has left the field
 * or tried to submit (`touched`).
 */
export function showConfirmationMismatch(
  password: string,
  confirmation: string,
  touched: boolean,
): boolean {
  if (!confirmationMismatch(password, confirmation)) return false;
  return touched || !password.startsWith(confirmation);
}
