import { describe, expect, it } from "vitest";
import {
  dateTimeValue,
  formatDateRange,
  formatDateValue,
  neutralRange,
  parseDateValue,
  parseTypedDate,
} from "./dates.ts";

// Jeudi 3 septembre 2026, 10 h (heure locale).
const now = new Date(2026, 8, 3, 10, 0);
const day = (y: number, m: number, d: number) =>
  ({ kind: "date", year: y, month: m, day: d }) as const;

describe("valeurs enregistrées", () => {
  it("lit un jour ou un instant, refuse le reste", () => {
    expect(parseDateValue("2026-09-03")).toEqual(day(2026, 9, 3));
    expect(parseDateValue("2026-09-03T12:30Z")).toEqual({
      kind: "datetime",
      time: Date.UTC(2026, 8, 3, 12, 30),
    });
    for (const bad of ["2026-02-30", "2026-9-3", "2026-09-03T24:00Z", "demain", 3, null]) {
      expect(parseDateValue(bad)).toBeNull();
    }
  });

  it("écrit un instant en UTC, à la minute", () => {
    expect(dateTimeValue(Date.UTC(2026, 8, 3, 12, 30, 45))).toBe("2026-09-03T12:30Z");
  });

  it("donne un texte neutre pour l'export", () => {
    expect(neutralRange("2026-09-03", null)).toBe("2026-09-03");
    expect(neutralRange("2026-09-03T12:30Z", "2026-09-03T14:00Z")).toBe(
      "2026-09-03 12:30 UTC → 2026-09-03 14:00 UTC",
    );
    expect(neutralRange("n'importe quoi", null)).toBe("Date");
  });
});

describe("affichage selon le lecteur", () => {
  it("suit le format choisi", () => {
    const d = day(2026, 9, 3);
    expect(formatDateValue(d, { format: "medium", relative: false }, now)).toBe("3 sept. 2026");
    expect(formatDateValue(d, { format: "numeric", relative: false }, now)).toBe("03/09/2026");
    expect(formatDateValue(d, { format: "iso", relative: false }, now)).toBe("2026-09-03");
    expect(formatDateValue(d, { format: "long", relative: false }, now)).toBe(
      "jeudi 3 septembre 2026",
    );
  });

  it("écrit les dates proches en toutes lettres si demandé", () => {
    const rel = { format: "medium", relative: true } as const;
    expect(formatDateValue(day(2026, 9, 3), rel, now)).toBe("aujourd’hui");
    expect(formatDateValue(day(2026, 9, 4), rel, now)).toBe("demain");
    expect(formatDateValue(day(2026, 9, 2), rel, now)).toBe("hier");
    expect(formatDateValue(day(2026, 9, 7), rel, now)).toBe("dans 4 jours");
    expect(formatDateValue(day(2026, 9, 20), rel, now)).toBe("20 sept. 2026");
  });

  it("affiche l'heure dans le fuseau du lecteur", () => {
    const local = new Date(2026, 8, 3, 14, 5);
    const value = parseDateValue(dateTimeValue(local));
    expect(value).not.toBeNull();
    if (!value) return;
    expect(formatDateValue(value, { format: "medium", relative: false }, now)).toBe(
      "3 sept. 2026 à 14:05",
    );
    expect(formatDateValue(value, { format: "iso", relative: false }, now)).toBe(
      "2026-09-03 14:05",
    );
  });

  it("affiche une plage", () => {
    expect(
      formatDateRange("2026-12-21", "2027-01-04", { format: "numeric", relative: false }, now),
    ).toBe("21/12/2026 → 04/01/2027");
    expect(formatDateRange("demain", null)).toBeNull();
  });
});

describe("saisie", () => {
  it("comprend les formats courants", () => {
    expect(parseTypedDate("2026-09-05", now)).toBe("2026-09-05");
    expect(parseTypedDate("5/9/2026", now)).toBe("2026-09-05");
    expect(parseTypedDate("05.09.27", now)).toBe("2027-09-05");
    expect(parseTypedDate("5 sept", now)).toBe("2026-09-05");
    expect(parseTypedDate("1er Décembre 2026", now)).toBe("2026-12-01");
    expect(parseTypedDate("3 août", now)).toBe("2027-08-03");
  });

  it("sans année, prend la prochaine occurrence", () => {
    expect(parseTypedDate("3/9", now)).toBe("2026-09-03");
    expect(parseTypedDate("2/9", now)).toBe("2027-09-02");
  });

  it("refuse l'ambigu et l'impossible", () => {
    expect(parseTypedDate("3 ju", now)).toBeNull();
    expect(parseTypedDate("31/2", now)).toBeNull();
    expect(parseTypedDate("Ada", now)).toBeNull();
  });
});
