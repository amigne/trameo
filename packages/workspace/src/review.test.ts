import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createPage } from "./ops.ts";
import { addDays, clearReview, isReviewDue, markReviewed, setReview } from "./review.ts";
import { readTree } from "./tree.ts";

const OWNER = "0193f0a0-0000-7000-8000-000000000001";

describe("review dates", () => {
  it("are set, read, moved by a review and cleared", () => {
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "Policy" });
    expect(readTree(doc).get(id)?.review).toBeNull();
    setReview(doc, id, { at: "2026-12-01", every: 30, owner: OWNER });
    const review = readTree(doc).get(id)?.review ?? null;
    expect(review).toEqual({ at: "2026-12-01", every: 30, owner: OWNER });
    expect(isReviewDue(review, "2026-11-30")).toBe(false);
    expect(isReviewDue(review, "2026-12-01")).toBe(true);

    markReviewed(doc, id, "2026-12-13");
    expect(readTree(doc).get(id)?.review?.at).toBe("2027-01-12");

    setReview(doc, id, { at: "2026-12-01", every: null, owner: OWNER });
    markReviewed(doc, id, "2026-12-13");
    expect(readTree(doc).get(id)?.review).toBeNull();

    setReview(doc, id, { at: "2026-12-01", every: 7, owner: null });
    clearReview(doc, id);
    expect(readTree(doc).get(id)?.review).toBeNull();
  });

  it("adds days across months and years", () => {
    expect(addDays("2026-12-25", 10)).toBe("2027-01-04");
    expect(addDays("2028-02-28", 1)).toBe("2028-02-29");
  });
});
