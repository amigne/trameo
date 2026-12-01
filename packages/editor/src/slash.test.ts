import { describe, expect, it } from "vitest";
import type { SlashItem } from "./contract.ts";
import { BlockRegistry } from "./registry.ts";
import { filterSlashItems } from "./slash.tsx";

const item = (id: string, command: string, title: string, keywords: string[] = []): SlashItem => ({
  id,
  command,
  title,
  keywords,
  run: () => {},
});

const items = [
  item("table", "table", "Tableau", ["colonnes", "table"]),
  item("columns-2", "columns2", "2 colonnes"),
  item("tabs", "tabs", "Onglets"),
  item("heading-1", "h1", "Titre 1"),
  item("toc", "toc", "Sommaire", ["table des matières"]),
];

describe("slash menu filter", () => {
  it("puts the exact English command first", () => {
    expect(filterSlashItems(items, "tab")[0]?.id).toBe("table");
    expect(filterSlashItems(items, "tabs")[0]?.id).toBe("tabs");
    expect(filterSlashItems(items, "h1")[0]?.id).toBe("heading-1");
  });

  it("still finds French titles and keywords", () => {
    expect(filterSlashItems(items, "onglets").map((i) => i.id)).toEqual(["tabs"]);
    expect(filterSlashItems(items, "colonnes")[0]?.id).toBe("columns-2");
    expect(filterSlashItems(items, "matieres").map((i) => i.id)).toEqual(["toc"]);
  });
});

describe("slash commands in the registry", () => {
  const module = (id: string, commands: string[]) => ({
    id,
    name: id,
    blocks: [
      {
        type: `${id}Block`,
        version: 1,
        extensions: [],
        slash: commands.map((c, i) => item(`${id}-${i}`, c, c)),
      },
    ],
  });

  it("rejects duplicates and malformed commands", () => {
    expect(() => new BlockRegistry([module("a", ["x"]), module("b", ["x"])])).toThrow(/\/x/);
    expect(() => new BlockRegistry([module("a", ["Bad Name"])])).toThrow(/invalid command/);
  });
});
