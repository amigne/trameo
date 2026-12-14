import { useMemo } from "react";
import { pageLabel } from "./labels.ts";
import { useWorkspace } from "./workspace.tsx";

/** Title of a page of the workspace, for relations (#318); "" when it is not known. */
export function usePageTitles(): (id: string) => string {
  const { tree } = useWorkspace();
  return useMemo(
    () => (id: string) => {
      const page = tree.get(id);
      return page && !tree.isInTrash(id) ? pageLabel(page.title) : "";
    },
    [tree],
  );
}
