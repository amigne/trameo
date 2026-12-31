// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { saveOpenedFiles } from "./native.ts";

const saved: [string, string][] = [];
let stop = () => {};

beforeEach(() => {
  saved.length = 0;
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    saved.push([this.getAttribute("href") ?? "", this.download]);
  });
  stop = saveOpenedFiles(document);
});

afterEach(() => {
  stop();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

/** Clicks the text of a link; whether the application still has to follow the link. */
function follows(link: string, type = "click", button = 0): boolean {
  document.body.innerHTML = link;
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, button });
  return document.querySelector("span")?.dispatchEvent(event) ?? false;
}

it("saves a file shown in a new tab, under its name (#902)", () => {
  const link =
    '<a href="/api/v1/files/a" target="_blank" data-file="Plan.pdf"><span>Plan</span></a>';
  expect(follows(link)).toBe(false);
  expect(follows(link, "auxclick", 1)).toBe(false);
  expect(saved.map(([, name]) => name)).toEqual(["Plan.pdf", "Plan.pdf"]);
  expect(saved[0]?.[0]).toMatch(/\/api\/v1\/files\/a$/);
});

it("saves a file kept on the device", () => {
  const link = '<a href="blob:null/1" target="_blank" data-file="a.txt"><span>a</span></a>';
  expect(follows(link)).toBe(false);
  expect(saved).toEqual([["blob:null/1", "a.txt"]]);
});

it("leaves the other links", () => {
  expect(follows('<a href="https://example.org/" target="_blank"><span>x</span></a>')).toBe(true);
  expect(follows('<a href="/page/a" target="_blank"><span>x</span></a>')).toBe(true);
  expect(follows('<a href="/api/v1/files/a" download="a"><span>x</span></a>')).toBe(true);
  // The menu of a right click.
  const file = '<a href="/api/v1/files/a" target="_blank"><span>x</span></a>';
  expect(follows(file, "auxclick", 2)).toBe(true);
  expect(saved).toEqual([]);
});
