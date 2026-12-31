/**
 * Server errors in the reader's language (ADR 0027): the API sends a stable `code` and
 * its `params` beside the English `detail`; a code this table does not know shows the
 * English text.
 */
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { t } from "./i18n.ts";

type Params = Record<string, unknown>;

const MESSAGES: Record<string, (params: Params) => string> = {
  // Not from the server: it gave no answer (`answered`, `api.ts`)
  unreachable: () => t("Cannot reach the server. Try again when the network is back."),
  // Codes reachable from the interface that had no translation (#557)
  ambiguous_credentials: () => t("Send either a token or a session cookie, not both."),
  conflict: () => t("This module uses a name already taken by an installed module."),
  already_installed: () => t("This package is already installed."),
  automation_invalid: (p) =>
    p.where === "module"
      ? t("The module “{{module}}” is not available in this workspace.", {
          module: String(p.message ?? ""),
        })
      : t("This automation is not valid ({{where}}).", { where: String(p.where ?? "") }),
  automation_changed: () =>
    t("Not saved: someone else changed this automation since you opened it."),
  too_many_automations: () => t("This workspace holds too many automations: delete some first."),
  button_refused: () => t("This button cannot be used."),
  comment_not_own: () => t("Only its author may do this."),
  invalid_comment: (p) =>
    typeof p.max === "number"
      ? t("A comment has {{max}} characters at most.", { max: p.max })
      : t("This comment cannot be saved."),
  page_write_refused: () => t("This change to the page was refused."),
  // Accounts and sign-in
  invalid_email: () => t("Invalid email address"),
  email_required: () => t("Email address required"),
  invalid_name: (p) => t("The name must have 1 to {{max}} characters", p),
  email_taken: () => t("An account already exists with this address"),
  setup_closed: () => t("The instance is already set up"),
  bad_setup_code: () => t("Incorrect setup code"),
  invitation_invalid: () => t("Invalid or expired invitation"),
  invitation_not_found: () => t("Invitation not found"),
  wrong_password: () => t("Current password is incorrect"),
  password_too_short: (p) => t("At least {{min}} characters", p),
  password_too_long: (p) => t("At most {{max}} characters", p),
  too_many_attempts: () => t("Too many attempts"),
  too_many_requests: () => t("Too many requests, try again in a moment"),
  too_many_attempts_wait: () => t("Too many attempts, try again in a few minutes"),
  server_busy: () => t("The server is busy, try again in a moment"),
  session_not_found: () => t("Session not found"),
  current_session: () => t("To end this session, sign out"),
  // Personal access tokens (ADR 0037)
  invalid_token_name: (p) => t("The name must have 1 to {{max}} characters", p),
  invalid_token_access: () => t("Unknown access: read or write"),
  invalid_token_expiry: () => t("The expiry date must be in the future"),
  too_many_tokens: (p) => t("An account may hold {{max}} tokens at most", p),
  token_without_workspace: () => t("Choose at least one workspace, or all of them"),
  token_not_found: () => t("Token not found"),
  session_required: () => t("Not available with an access token: sign in instead"),
  // Native clients (ADR 0041)
  token_required: () => t("Only with a token"),
  password_change_in_browser: () =>
    t("Choose your own password in a browser first, then sign in here"),
  invalid_server: () => t("Invalid server address"),
  server_unreachable: () => t("Cannot reach the server."),
  not_a_trameo_server: () => t("No Trameo instance answers at this address"),
  // PDF made by the server (ADR 0038)
  pdf_renderer_unavailable: () => t("The rendering service does not answer"),
  pdf_server_unavailable: () => t("The server does not make PDFs"),
  password_change_required: () => t("Choose a new password before going on"),
  temporary_password_expired: () =>
    t("This temporary password has expired: ask the administrator for a new one"),
  bad_credentials: () => t("Incorrect address or password"),
  account_not_found: () => t("Account not found"),
  login_required: () => t("Sign-in required"),
  admin_only: () => t("Reserved for administrators"),
  account_disabled: () => t("This account is disabled: contact the administrator"),
  own_account: () => t("You cannot do this to your own account"),
  last_admin: () => t("The instance must keep at least one administrator"),
  owned_workspaces: (p) =>
    t("Hand over or delete the shared workspaces you alone own first: {{workspaces}}", p),
  // Workspaces and members
  workspace_not_found: () => t("Workspace not found"),
  shared_workspace_not_found: () => t("Shared workspace not found"),
  role_forbidden: () => t("Action reserved for another role"),
  last_owner: () => t("The workspace must keep at least one owner"),
  personal_not_shared: () => t("A personal workspace cannot be shared"),
  no_account_with_email: () =>
    t("No account with this address: ask the administrator for an invitation"),
  already_member: () => t("Already a member of this workspace"),
  member_not_found: () => t("Member not found"),
  personal_owner: () => t("You remain the owner of your personal workspace"),
  personal_not_left: () => t("You cannot leave your personal workspace"),
  personal_not_deleted: () => t("A personal workspace cannot be deleted"),
  deleted_workspace_not_found: () => t("Deleted workspace not found"),
  // Pages, databases, files
  page_not_found: () => t("Page not found"),
  // Moving pages to another workspace (#414)
  page_trashed: () => t("A page in the trash cannot be moved"),
  too_many_pages: () => t("Too many pages to move at once"),
  destination_not_found: () => t("The destination does not exist"),
  destination_trashed: () => t("The destination is in the trash"),
  same_workspace: () => t("The page is already in this workspace"),
  not_a_page: () => t("This item is not a page"),
  not_a_database: () => t("This item is not a database"),
  database_not_found: () => t("Database not found"),
  row_not_found: () => t("Row not found in this database"),
  file_not_found: () => t("File not found"),
  file_too_large: () => t("File too large"),
  request_too_large: () => t("Request too large"),
  file_id_taken: () => t("This identifier already refers to another file"),
  storage_quota_exceeded: (p) =>
    t("Your storage quota ({{quota_mb}} MB) is used up: remove files or ask the administrator", p),
  storage_full: () => t("The server is running out of disk space: ask the administrator"),
  // Backups
  backup_running: () => t("A backup is already running"),
  backup_requested: () => t("A backup is already requested"),
  // Exports
  export_not_found: () => t("Unknown export"),
  export_not_ready: () => t("The export is not available: prepare it again."),
  export_busy: () => t("Other exports are still being prepared: try again in a moment."),
  export_failed: () => t("Unexpected error during the export (see the worker's log)."),
  export_interrupted: () => t("The export was interrupted: start it again."),
  // Imports
  import_not_found: () => t("Unknown import"),
  too_many_imports: () => t("Wait for your imports in progress to finish"),
  import_interrupted: () => t("The server restarted during the import: send the archive again."),
  import_failed: () => t("Unexpected error during the import (see the log)."),
  import_expired: () => t("The import waited too long for an answer: send the archive again."),
  import_refused: () => t("You can no longer write in this workspace: nothing was imported."),
  import_too_long: () => t("The import took too long and was stopped."),
  import_not_waiting: () => t("This import does not wait for answers"),
  import_person_unknown: () => t("This person is not part of the import"),
  member_unknown: () => t("This account is not a member of the workspace"),
  workspace_gone: () => t("The workspace no longer exists"),
  archive_empty: () => t("Empty archive"),
  upload_lost: () =>
    t("The file did not reach the server. Try again, or import it from a web browser."),
  archive_too_large: () => t("Archive too large"),
  archive_unreadable: () => t("Unreadable archive: neither zip nor tar"),
  archive_entry_unreadable: (p) => t("Unreadable entry: {{name}}", p),
  archive_too_many_files: (p) => t("More than {{max}} files in the archive", p),
  archive_part_too_large: (p) => t("Part too large: {{name}}", p),
  trameo_archive_invalid: () => t("This is not a Trameo archive, or it is damaged"),
  trameo_archive_newer: () =>
    t("This Trameo archive comes from a newer version: update this server first"),
  affine_unreadable: () => t("Unreadable AFFiNE backup"),
  affine_file_missing: (p) => t("File missing from the AFFiNE backup: {{name}}", p),
  affine_too_many_documents: (p) => t("More than {{max}} documents in the backup", p),
  not_affine_backup: () =>
    t("This file is not an AFFiNE workspace backup (Workspace settings › Storage › Full backup)"),
  connection_not_found: () =>
    t("This request has expired or was already answered: start again from the application."),
  no_personal_workspace: () => t("Your account has no personal workspace."),
  notion_error: () => t("The Notion import failed."),
  notion_denied: () => t("Notion refused the token: check it, then try again."),
  notion_unreachable: (p) => t("Notion does not answer ({{reason}}).", p),
  notion_rate_limited: () => t("Notion limits requests: try again later."),
  notion_status: (p) => t("Notion answered {{status}}: {{message}}", p),
  notion_unexpected: () => t("Unexpected answer from Notion"),
  notion_too_many_pages: (p) => t("More than {{max}} pages: import refused", p),
  notion_no_pages: () =>
    t(
      "The Notion connection can access no page: in Notion, open the pages to import, then “⋯ › Connections” and add the connection.",
    ),
  // AI (ADR 0032)
  ai_unavailable: () => t("AI is not set up on this server."),
  ai_no_master_key: () => t("AI is not set up on this server."),
  ai_instance_disabled: () => t("An administrator turned AI off."),
  ai_workspace_disabled: () => t("AI is turned off in this workspace."),
  ai_page_disabled: () => t("AI is turned off for this page."),
  ai_no_local_key: () => t("Only local models may read this page, and none can be used here."),
  ai_conversation_local_only: () =>
    t("This conversation can only be continued with a local model."),
  ai_no_key: () => t("No AI key can be used here."),
  ai_key_not_found: () => t("AI key not found"),
  ai_provider_refused: (p) => reasonText(String(p.reason ?? "")),
  ai_address_blocked: () =>
    t("This address is on a private network: an administrator must allow it."),
  ai_custom_url_forbidden: () => t("An administrator does not allow custom URLs here."),
  ai_url_required: () => t("A URL is required for a self-hosted model."),
  ai_bad_url: () => t("Invalid URL: give an http or https address."),
  ai_secret_required: () => t("An API key is required."),
  ai_unknown_model: () => t("Unknown model"),
  ai_bad_database: () => t("The assistant proposed a database that cannot be read. Ask again."),
  ai_quota_exceeded: ({ resets_at }) =>
    t("Your quota on this key is used up until {{date}}: choose another key.", {
      date:
        typeof resets_at === "string"
          ? dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(
              new Date(resets_at),
            )
          : "",
    }),
  ai_quota_personal: () => t("A personal key has no quota."),
  ai_key_unreadable: () => t("This key can no longer be read: enter it again."),
  ai_conversation_not_found: () => t("Conversation not found"),
  ai_proposal_local_only: () => t("Only a local model can go on from this proposal. Start again."),
  ai_bad_order: () => t("Each level of keys must appear once."),
  ai_bad_network: () => t("Invalid host or network"),
  ai_bad_embedding: () => t("Choose an embedding model of an instance key."),
  ai_embedding_only: () =>
    t("This provider only serves semantic search: add it as an instance key."),
  workspace_required: () => t("Workspace required"),
};

/** Why an answer stopped, in the reader's words. */
export function reasonText(reason: string): string {
  switch (reason) {
    case "key_refused":
      return t("The provider refused the key.");
    case "rate_limited":
      return t("The provider limits requests for now: try again in a moment.");
    case "provider_unavailable":
    case "unreachable":
    case "timeout":
      return t("The provider cannot be reached for now.");
    case "address_blocked":
      return t("This address is on a private network: an administrator must allow it.");
    case "key_unreadable":
      return t("This key can no longer be read: enter it again.");
    case "not_found":
      return t("The provider does not know this model.");
    case "no_image":
      return t("The provider drew no image: it may have refused the description.");
    case "provider_response_too_large":
      return t("The provider's answer is too large.");
    case "image_too_large":
      return t("The image is larger than the files this server accepts.");
    case "storage_full":
      return t("The server is running out of disk space: ask the administrator");
    case "storage_quota_exceeded":
      return t("Your storage quota is used up: remove files or ask the administrator.");
    case "not_supported":
      return t("This provider does not generate images.");
    case "stopped":
      return t("Stopped.");
    case "page_restricted":
      return t("This page shows content that AI may not read here: it cannot be translated.");
    case "page_too_long":
      return t("This page is too long to be translated.");
    case "page_empty":
      return t("There is no text to translate in this page.");
    case "translation_incomplete":
      return t(
        "The model could not translate the whole page: nothing was kept. Try again, or choose another model.",
      );
    case "quota_exceeded":
      return t("The quota of this key ran out before the end: nothing was kept.");
    case "bad_database":
      return t("The assistant proposed a database that cannot be read. Ask again.");
    default:
      return reason.includes(" ") ? reason : t("The provider could not answer.");
  }
}

/** The message of a server error: translated from its code, else its English text. */
export function serverMessage(
  code: unknown,
  params: unknown,
  detail: string | null | undefined,
): string | null {
  const message =
    typeof code === "string" && Object.hasOwn(MESSAGES, code) ? MESSAGES[code] : undefined;
  if (message) {
    const values = typeof params === "object" && params !== null ? (params as Params) : {};
    return message(values);
  }
  return detail ?? null;
}
