import { expect, it } from "vitest";
import { MAX_MARKDOWN, shortened } from "./page.ts";

it("leaves a text that fits as it is", () => {
  expect(shortened("a b")).toBe("a b");
});

it("cuts a text after a paragraph, or a word, or anywhere at worst (#972)", () => {
  const paragraph = "word ".repeat(100).trim();
  const paragraphs = Array(3000).fill(paragraph).join("\n\n");
  expect(shortened(paragraphs).endsWith(paragraph)).toBe(true);
  const single = shortened(`# Title\n\n${"word ".repeat(300_000)}`);
  expect(single.length).toBeGreaterThan(MAX_MARKDOWN - 10);
  expect(single.endsWith("word")).toBe(true);
  const pictures = shortened(`a${"😀".repeat(MAX_MARKDOWN)}`);
  expect(pictures.length).toBe(MAX_MARKDOWN - 1);
  expect(pictures.endsWith("😀")).toBe(true);
});
