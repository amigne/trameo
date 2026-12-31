/**
 * The wizard of Mermaid diagrams (#503): the kind of diagram, then a form with a live
 * preview. It opens on a new block, or on a diagram it can read back (`readDiagram`).
 */
import { Button, Dialog } from "@trameo/ui";
import {
  Brain,
  CalendarRange,
  ChartPie,
  History,
  type LucideIcon,
  MessagesSquare,
  Workflow,
} from "lucide-react";
import { useRef, useState } from "react";
import { t } from "../i18n.ts";
import { MermaidPreview } from "../mermaid.tsx";
import { DiagramForm } from "./forms.tsx";
import {
  DIAGRAM_KINDS,
  type Diagram,
  type DiagramKind,
  emptyDiagram,
  readDiagram,
  writeDiagram,
} from "./model.ts";

const KINDS: Readonly<
  Record<DiagramKind, { icon: LucideIcon; label: () => string; use: () => string }>
> = {
  flowchart: {
    icon: Workflow,
    label: () => t("Flowchart"),
    use: () => t("Steps linked by arrows"),
  },
  sequence: {
    icon: MessagesSquare,
    label: () => t("Sequence diagram"),
    use: () => t("Messages between participants, in order"),
  },
  gantt: {
    icon: CalendarRange,
    label: () => t("Gantt chart"),
    use: () => t("Tasks with their dates"),
  },
  mindmap: {
    icon: Brain,
    label: () => t("Mind map"),
    use: () => t("Ideas around a central one"),
  },
  timeline: {
    icon: History,
    label: () => t("Timeline"),
    use: () => t("Events by period"),
  },
  pie: {
    icon: ChartPie,
    label: () => t("Pie chart"),
    use: () => t("Shares of a whole"),
  },
};

export default function DiagramWizard({
  source,
  onSave,
  onWrite,
  onExample,
  onClose,
}: {
  /** What the block holds now. */
  source: string;
  /** Writes the source in the block. */
  onSave: (source: string) => void;
  /** Leaves the wizard to write the source by hand. */
  onWrite: () => void;
  onExample: () => void;
  onClose: () => void;
}) {
  // What the block held when the diagram was read: someone else may change it meanwhile.
  const [base] = useState(source);
  const [read] = useState(() => (source.trim() === "" ? null : readDiagram(source)));
  const unreadable = source.trim() !== "" && read === null;
  const [diagram, setDiagram] = useState<Diagram | null>(read);
  // Those left to look at another kind.
  const drafts = useRef(new Map<DiagramKind, Diagram>());
  const [changed, setChanged] = useState(false);
  const [leaving, setLeaving] = useState(false);

  const written = diagram && writeDiagram(diagram);
  const overtaken = diagram !== null && source !== base;

  const close = () => {
    if (changed) setLeaving(true);
    else onClose();
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && close()}
      size="wide"
      title={diagram ? KINDS[diagram.kind].label() : t("Diagram wizard")}
      description={
        diagram
          ? t("The Mermaid source is written for you. It can still be edited in the block.")
          : t("Choose a kind of diagram, then fill it in.")
      }
    >
      {diagram === null ? (
        <div className="trameo-wizard-choice">
          {unreadable && (
            <p className="trameo-wizard-note" role="status">
              {t(
                "The wizard cannot read this diagram: edit its source in the block. A diagram made here replaces it.",
              )}
            </p>
          )}
          <ul className="trameo-wizard-kinds">
            {DIAGRAM_KINDS.map((kind) => {
              const { icon: Icon, label, use } = KINDS[kind];
              return (
                <li key={kind}>
                  <button
                    type="button"
                    className="trameo-wizard-kind"
                    onClick={() => setDiagram(drafts.current.get(kind) ?? emptyDiagram(kind))}
                  >
                    <Icon
                      className="trameo-wizard-kind-icon"
                      size={20}
                      strokeWidth={1.75}
                      aria-hidden
                    />
                    <span className="trameo-wizard-kind-text">
                      <strong className="trameo-wizard-kind-name">{label()}</strong>
                      <span className="trameo-wizard-kind-use">{use()}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="trameo-wizard-others">
            <Button onClick={onWrite}>
              {unreadable ? t("Edit the source") : t("Start from an empty source")}
            </Button>
            {!unreadable && <Button onClick={onExample}>{t("Start from an example")}</Button>}
          </div>
        </div>
      ) : (
        <>
          <div
            className="trameo-wizard-body"
            data-wide={diagram.kind === "gantt" || diagram.kind === "timeline" || undefined}
          >
            <form className="trameo-wizard-form" onSubmit={(event) => event.preventDefault()}>
              <DiagramForm
                diagram={diagram}
                onChange={(next) => {
                  setDiagram(next);
                  setChanged(true);
                }}
              />
            </form>
            <section className="trameo-wizard-preview" aria-label={t("Preview")}>
              {written === null ? (
                <p>{t("The diagram appears here as you fill it in.")}</p>
              ) : (
                <MermaidPreview source={written} />
              )}
            </section>
          </div>
          <div className="trameo-wizard-footer">
            {leaving ? (
              <>
                <p role="alert">{t("What you filled in will be lost.")}</p>
                <Button autoFocus onClick={() => setLeaving(false)}>
                  {t("Keep editing")}
                </Button>
                <Button onClick={onClose}>{t("Close without saving")}</Button>
              </>
            ) : (
              <>
                {read === null && (
                  <Button
                    variant="ghost"
                    onClick={() => {
                      drafts.current.set(diagram.kind, diagram);
                      setDiagram(null);
                    }}
                  >
                    {t("Another kind of diagram")}
                  </Button>
                )}
                <p role="status">
                  {overtaken &&
                    t("Someone changed this diagram meanwhile: saving replaces their version.")}
                </p>
                <Button onClick={close}>{t("Cancel")}</Button>
                <Button
                  variant="primary"
                  disabled={written === null}
                  onClick={() => {
                    if (written !== null) onSave(written);
                  }}
                >
                  {overtaken
                    ? t("Replace their version")
                    : base.trim() === ""
                      ? t("Insert the diagram")
                      : t("Update the diagram")}
                </Button>
              </>
            )}
          </div>
        </>
      )}
    </Dialog>
  );
}
