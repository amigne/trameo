// @vitest-environment happy-dom
/** Addresses of the app (#574): English paths, the French ones of before still opened. */
import { describe, expect, it } from "vitest";
import { currentPath, graphPath, parse } from "./navigation.ts";

const ID = "0193a000-0000-7000-8000-000000000000";

describe("navigation", () => {
  it("opens the English paths", () => {
    expect(parse("/trash")).toEqual({ kind: "trash" });
    expect(parse("/properties")).toEqual({ kind: "properties" });
    expect(parse("/templates")).toEqual({ kind: "templates" });
    expect(parse("/graph")).toEqual({ kind: "graph", centre: null });
    expect(parse(graphPath(ID))).toEqual({ kind: "graph", centre: ID });
  });

  it("still opens the French paths, as their English ones", () => {
    expect(parse("/corbeille")).toEqual({ kind: "trash" });
    expect(parse("/proprietes")).toEqual({ kind: "properties" });
    expect(parse("/modeles")).toEqual({ kind: "templates" });
    expect(parse(`/graphe/${ID}`)).toEqual({ kind: "graph", centre: ID });
    expect(currentPath("/corbeille")).toBe("/trash");
    expect(currentPath(`/graphe/${ID}`)).toBe(`/graph/${ID}`);
  });

  it("leaves other paths alone", () => {
    expect(currentPath("/corbeilles")).toBe("/corbeilles");
    expect(currentPath("/graphes")).toBe("/graphes");
    expect(currentPath(`/p/${ID}`)).toBe(`/p/${ID}`);
    expect(parse("/corbeilles")).toEqual({ kind: "home" });
  });
});
