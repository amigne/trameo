import { describe, expect, it } from "vitest";
import { collectFileIds, exportPath, formatSize } from "./files.ts";

describe("fichiers joints", () => {
  it("calcule le chemin d'export comme le serveur", () => {
    const id = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0";
    expect(exportPath(id, "Photo de vacances (1).jpg")).toBe(
      "fichiers/0f1e2d3c-Photo-de-vacances--1-.jpg",
    );
    expect(exportPath(id, "")).toBe("fichiers/0f1e2d3c-fichier");
    expect(exportPath(id, "a/b\\c:d*e?f#g%h[i]")).toBe("fichiers/0f1e2d3c-a-b-c-d-e-f-g-h-i-");
    expect(exportPath(id, "Été.pdf")).toBe("fichiers/0f1e2d3c-Été.pdf");
  });

  it("relève les fichiers cités, blocs et marques", () => {
    const a = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0";
    const b = "1a2b3c4d-0000-4000-8000-000000000001";
    const found = collectFileIds({
      type: "doc",
      content: [
        { type: "image", attrs: { fileId: a } },
        { type: "callout", content: [{ type: "file", attrs: { fileId: b } }] },
        { type: "file", attrs: { fileId: "pas-un-uuid" } },
        { type: "file", attrs: { fileId: a.toUpperCase() } },
        {
          type: "paragraph",
          content: [{ type: "text", text: "t", marks: [{ type: "x", attrs: { fileId: b } }] }],
        },
      ],
    });
    expect([...found].sort()).toEqual([a, b]);
  });

  it("affiche les tailles en français", () => {
    expect(formatSize(0)).toBe("0 octet");
    expect(formatSize(12)).toBe("12 octets");
    expect(formatSize(3500)).toBe("3,4 Ko");
    expect(formatSize(5 * 1024 * 1024)).toBe("5 Mo");
    expect(formatSize(150 * 1024 * 1024)).toBe("150 Mo");
  });
});
