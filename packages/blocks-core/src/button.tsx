/**
 * Button that runs an automation (#250): a label, an icon, a style, the automation it
 * runs and who may click it (the page's editors, or all its readers). The run uses the
 * rights of the person who clicks. The application gives the state of the button and
 * runs it through the `ButtonHost`.
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import {
  BLOCK_ID_ATTR,
  type BlockDefinition,
  type BlockNode,
  type ButtonOutcome,
  buttonHostOf,
  newBlockId,
  nodeView,
} from "@trameo/editor";
import { MousePointerClick, Settings2 } from "lucide-react";
import { useEffect, useReducer, useState } from "react";
import { msg, t } from "./i18n.ts";

export const BUTTON_TYPE = "automationButton";
const STYLES = ["primary", "secondary"] as const;

function label(node: { attrs?: Record<string, unknown> | null }): string {
  const value = node.attrs?.label;
  return typeof value === "string" ? value : "";
}

function reasonText(reason: string | null): string {
  switch (reason) {
    case "no_right":
      return t("You cannot use this button.");
    case "paused":
      return t("Its automation is paused.");
    case "suspended":
      return t("Its automation is suspended.");
    case "missing":
      return t("No automation is linked to this button.");
    case "not_a_button":
      return t("Its automation cannot be started by a button.");
    case "not_linked":
      return t("Its automation must be chosen again in the button settings.");
    case "offline":
      return t("This button needs the network.");
    default:
      return "";
  }
}

export function ButtonView({ node, editor, updateAttributes, selected }: NodeViewProps) {
  const host = buttonHostOf(editor);
  const [, refresh] = useReducer((n: number) => n + 1, 0);
  useEffect(() => host?.subscribe(refresh), [host]);
  const [open, setOpen] = useState(false);
  const automationAttr = typeof node.attrs.automation === "string" ? node.attrs.automation : "";
  const allowAttr = node.attrs.allow === "readers" ? "readers" : "editors";
  const [outcome, setOutcome] = useState<ButtonOutcome | null>(null);
  const blockId = typeof node.attrs[BLOCK_ID_ATTR] === "string" ? node.attrs[BLOCK_ID_ATTR] : "";
  const state = host && blockId ? host.state(blockId) : null;
  const text = label(node) || state?.name || t("Button");
  const icon = typeof node.attrs.icon === "string" ? node.attrs.icon : "";
  const style = node.attrs.style === "secondary" ? "secondary" : "primary";
  const editable = editor.isEditable;
  const disabled = !host || !state?.canClick || outcome?.state === "running";
  const why = state && !state.canClick ? reasonText(state.reason) : "";
  const offered = host?.automations() ?? [];
  const [linkFailed, setLinkFailed] = useState(false);
  const [asking, setAsking] = useState(false);
  // The one it runs now, even when this person may not choose it.
  const automations =
    automationAttr && !offered.some((a) => a.id === automationAttr)
      ? [{ id: automationAttr, name: state?.name || t("Another automation") }, ...offered]
      : offered;
  // Asked about one automation, never run another.
  // biome-ignore lint/correctness/useExhaustiveDependencies: a change is the trigger.
  useEffect(() => setAsking(false), [blockId, automationAttr]);
  // New settings: the state is read again once they had time to reach the server.
  // biome-ignore lint/correctness/useExhaustiveDependencies: the settings are the trigger.
  useEffect(() => {
    if (!host || !blockId) return;
    const timers = [400, 1500].map((ms) => setTimeout(() => host.reload(blockId), ms));
    return () => {
      for (const timer of timers) clearTimeout(timer);
    };
  }, [host, blockId, automationAttr, allowAttr]);

  const choose = async (automation: string) => {
    // A button copied in its own page has no identifier of its own yet; one copied from
    // another page gets its own, so that the first one stays as it is.
    const id = blockId && !state?.confirm ? blockId : newBlockId();
    if (automation || automationAttr) {
      const linked = host ? await host.link(id, automation || null) : false;
      setLinkFailed(!linked);
      if (!linked) return;
    }
    updateAttributes({ [BLOCK_ID_ATTR]: id, automation: automation || null });
    host?.reload(id);
  };

  const click = async (confirmed: string | null) => {
    if (!host || disabled) return;
    if (state?.confirm && confirmed !== state.automationId) {
      setOutcome(null);
      setAsking(true);
      return;
    }
    setAsking(false);
    setOutcome({ state: "running" });
    setOutcome(await host.click(blockId, confirmed));
  };

  return (
    <NodeViewWrapper
      className="trameo-button-block"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      <div className="trameo-button-row">
        <button
          type="button"
          className="trameo-button"
          data-style={style}
          disabled={disabled}
          aria-disabled={disabled}
          title={why || undefined}
          onClick={() => void click(null)}
        >
          {icon && <span aria-hidden="true">{icon}</span>}
          <span>{text}</span>
        </button>
        {editable && (
          <button
            type="button"
            className="trameo-button-settings"
            aria-label={t("Button settings")}
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            <Settings2 aria-hidden="true" />
          </button>
        )}
        <span className="trameo-button-status" role="status">
          {outcome?.state === "running" && t("Running…")}
          {outcome?.state === "done" && t("Run finished")}
          {outcome?.state === "queued" && t("Finishes when the network is back")}
          {outcome?.state === "failed" &&
            (outcome.error ? t("Failed: {{error}}", { error: outcome.error }) : t("Failed"))}
          {outcome?.state === "failed" && state?.canSeeLog && state.automationId && (
            <button
              type="button"
              className="trameo-button-log"
              onClick={() => state.automationId && host?.openLog(state.automationId)}
            >
              {t("See the run log")}
            </button>
          )}
          {!outcome && why && <span className="trameo-button-why">{why}</span>}
        </span>
      </div>
      {asking && !disabled && state && (
        <div className="trameo-button-confirm" role="alert">
          <span>
            {t(
              "This button comes from another page, or its automation was changed. Run “{{name}}”?",
              {
                name: state.name,
              },
            )}
          </span>
          <button
            type="button"
            className="trameo-button-log"
            onClick={() => void click(state.automationId)}
          >
            {t("Run")}
          </button>
          <button type="button" className="trameo-button-log" onClick={() => setAsking(false)}>
            {t("Cancel")}
          </button>
        </div>
      )}
      {editable && open && (
        <div className="trameo-button-form">
          <label>
            <span>{t("Label")}</span>
            <input
              className="trameo-button-field"
              value={label(node)}
              placeholder={state?.name || t("Button")}
              onChange={(e) => updateAttributes({ label: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Icon")}</span>
            <input
              className="trameo-button-field"
              value={icon}
              maxLength={8}
              placeholder="▶"
              onChange={(e) => updateAttributes({ icon: e.target.value })}
            />
          </label>
          <label>
            <span>{t("Style")}</span>
            <select
              className="trameo-button-field"
              value={style}
              onChange={(e) => updateAttributes({ style: e.target.value })}
            >
              {STYLES.map((s) => (
                <option key={s} value={s}>
                  {s === "primary" ? t("Filled") : t("Outlined")}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>{t("Automation")}</span>
            <select
              className="trameo-button-field"
              value={automationAttr}
              onChange={(e) => void choose(e.target.value)}
            >
              <option value="">{t("Choose…")}</option>
              {automations.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>{t("Who can click")}</span>
            <select
              className="trameo-button-field"
              value={node.attrs.allow === "readers" ? "readers" : "editors"}
              onChange={(e) => updateAttributes({ allow: e.target.value })}
            >
              <option value="editors">{t("Editors of the page")}</option>
              <option value="readers">{t("Everyone who can read the page")}</option>
            </select>
          </label>
          {(state?.reason === "not_linked" || (state?.canClick && state.confirm)) &&
            offered.some((a) => a.id === automationAttr) && (
              <button
                type="button"
                className="trameo-button-log"
                onClick={() => void choose(automationAttr)}
              >
                {t("Choose this automation again")}
              </button>
            )}
          {linkFailed && (
            <p className="trameo-button-hint" role="alert">
              {t("The automation could not be chosen. Check the network, then try again.")}
            </p>
          )}
          {offered.length === 0 && (
            <p className="trameo-button-hint">
              {t("Only someone who manages automations can choose the automation.")}
            </p>
          )}
        </div>
      )}
    </NodeViewWrapper>
  );
}

const textAttr = (name: string, fallback: string | null) => ({
  default: fallback,
  parseHTML: (element: HTMLElement) => element.getAttribute(`data-${name}`) ?? fallback,
  renderHTML: (attributes: Record<string, unknown>) =>
    attributes[name] == null ? {} : { [`data-${name}`]: String(attributes[name]) },
});

const AutomationButton = Node.create({
  name: BUTTON_TYPE,
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    return {
      label: textAttr("label", ""),
      icon: textAttr("icon", ""),
      style: textAttr("style", "primary"),
      automation: textAttr("automation", null),
      allow: textAttr("allow", "editors"),
    };
  },
  parseHTML: () => [{ tag: 'div[data-type="automation-button"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, { "data-type": "automation-button" }),
  ],
  addNodeView: () => nodeView(ButtonView),
});

export const automationButton: BlockDefinition = {
  type: BUTTON_TYPE,
  version: 1,
  extensions: [AutomationButton],
  toMarkdown: (node: BlockNode, ctx) => ctx.escape(label(node)),
  plainText: (node: BlockNode) => label(node),
  slash: [
    {
      id: "automation-button",
      command: "button",
      title: msg("Button"),
      description: msg("Runs an automation when clicked"),
      keywords: [msg("button"), msg("automation"), msg("run")],
      icon: MousePointerClick,
      group: msg("Other blocks"),
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent([
            { type: BUTTON_TYPE, attrs: { [BLOCK_ID_ATTR]: newBlockId() } },
            { type: "paragraph" },
          ])
          .run(),
    },
  ],
};
