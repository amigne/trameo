import { describe, expect, it } from "vitest";
import {
  anniversaryYears,
  CLOTH,
  inLetter,
  isFirstLaunch,
  resetFirstLaunch,
  sequenceStep,
} from "./flourish.tsx";

function run(keys: string[]): boolean {
  let position = 0;
  let done = false;
  for (const key of keys) {
    const step = sequenceStep(position, key);
    position = step.position;
    done = done || step.done;
  }
  return done;
}

const FULL = [
  "ArrowUp",
  "ArrowUp",
  "ArrowDown",
  "ArrowDown",
  "ArrowLeft",
  "ArrowRight",
  "ArrowLeft",
  "ArrowRight",
  "b",
  "a",
];

describe("sequenceStep", () => {
  it("completes on the whole sequence, letters in either case", () => {
    expect(run(FULL)).toBe(true);
    expect(run([...FULL.slice(0, 8), "B", "A"])).toBe(true);
  });

  it("does not complete on a partial or broken sequence", () => {
    expect(run(FULL.slice(0, 9))).toBe(false);
    expect(run([...FULL.slice(0, 5), "x", ...FULL.slice(5)])).toBe(false);
  });

  it("starts over after a wrong key and accepts extra leading ups", () => {
    expect(run(["x", "ArrowUp", ...FULL])).toBe(true);
    expect(run(["ArrowUp", ...FULL])).toBe(true);
  });
});

describe("anniversaryYears", () => {
  it("counts the years on 7 December after the first release", () => {
    expect(anniversaryYears("2027-12-07")).toBe(1);
    expect(anniversaryYears("2031-12-07")).toBe(5);
  });

  it("is null on other days and on the release day itself", () => {
    expect(anniversaryYears("2026-12-07")).toBeNull();
    expect(anniversaryYears("2027-12-08")).toBeNull();
    expect(anniversaryYears("2027-07-12")).toBeNull();
  });
});

describe("first launch", () => {
  it("is first only once per device", () => {
    const kept = new Map<string, string>();
    const storage = {
      getItem: (key: string) => kept.get(key) ?? null,
      setItem: (key: string, value: string) => void kept.set(key, value),
    };
    resetFirstLaunch();
    expect(isFirstLaunch(storage)).toBe(true);
    expect(isFirstLaunch(storage)).toBe(true);
    resetFirstLaunch();
    expect(isFirstLaunch(storage)).toBe(false);
    resetFirstLaunch();
    expect(isFirstLaunch(undefined)).toBe(false);
  });

  it("weaves a T in the middle of the cloth", () => {
    const rows = Array.from({ length: CLOTH }, (_, row) =>
      Array.from({ length: CLOTH }, (_, column) => (inLetter(row, column) ? "#" : ".")).join(""),
    );
    expect(rows.slice(1, 10)).toEqual([
      "...........",
      "..#######..",
      "..#######..",
      "....###....",
      "....###....",
      "....###....",
      "....###....",
      "....###....",
      "...........",
    ]);
  });
});
