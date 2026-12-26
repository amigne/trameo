/** What the client keeps in memory of the server's answers, from one account to the next. */
import type { QueryClient } from "@tanstack/react-query";

/**
 * Forgets every answer but the session's when the account changes, or when its session has
 * ended: an answer still on its way is given up too, so that it is not kept afterwards.
 */
export function keepAnswersOf(
  client: QueryClient,
  previous: string | null,
  current: string | null,
): void {
  if (previous === null || previous === current) return;
  const others = {
    predicate: ({ queryKey }: { queryKey: readonly unknown[] }) => queryKey[0] !== "session",
  };
  void client.cancelQueries(others);
  client.removeQueries(others);
  client.getMutationCache().clear();
}
