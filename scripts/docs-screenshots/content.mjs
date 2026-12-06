/**
 * Demo content of the screenshots (#46): the trip of the tutorial, in each language,
 * as a zip of Markdown files for the Markdown import.
 */

const CONTENT = {
  en: {
    folder: "Travel",
    database: "Activities",
    columns: { status: "Status", day: "Day", cost: "Cost" },
    rows: [
      { title: "Tram 28", status: "Booked", day: "2027-05-11", cost: 3 },
      { title: "Oceanarium", status: "To book", day: "2027-05-12", cost: 25 },
      { title: "Fado evening", status: "To book", day: "2027-05-13", cost: 40 },
      { title: "Sintra day trip", status: "Idea", day: "2027-05-14", cost: 18 },
    ],
    // Content of the second row, shown under its record.
    recordNotes: [
      "Book online to skip the queue.",
      "Allow two hours; the shark tank is the highlight.",
    ],
    search: "fado",
    comment: {
      passage: "a fado evening",
      text: "Shall we book it for Thursday? ",
      reply: "Yes, I'll book two seats.",
    },
    daily: {
      title: "Day in Lisbon",
      sections: [
        ["Plan", ["Morning: ", "Afternoon: ", "Evening: "]],
        ["Spent today", []],
        ["Best moment", []],
      ],
    },
    files: {
      "Trip to Lisbon.md": `---
title: Trip to Lisbon
icon: ✈️
tags: [travel]
---
Five days in Lisbon in May, with Ana and Tom: trams, tiles, pastries and a fado evening.

## Ideas

- Walk up to the Alfama viewpoints at sunset
- Eat pastéis de nata in Belém
- Take the train to Sintra for a day

## To do

- [x] Book the flights
- [ ] Find a hotel near Baixa
- [ ] Book the fado evening

> [!tip] Passports
> Check that they are valid until at least June.
`,
      "Trip to Lisbon/Itinerary.md": `---
title: Itinerary
tags: [travel, to prepare]
---
## Day 1

Arrival at noon, check-in, then a first walk through Baixa and Chiado.

## Day 2

Tram 28 in the morning, the castle, and a fado evening in Alfama.
`,
      "Trip to Lisbon/Budget.md": `---
title: Budget
tags: [to prepare]
---
| Item | Amount |
| --- | --- |
| Flights | 320 € |
| Hotel | 450 € |
| Activities | 90 € |
`,
      "Trip to Lisbon/Lisbon.md": `---
title: Lisbon
icon: 🏙️
tags: [travel, to prepare]
Nights: 3
Arrival: 2027-05-10
Booked: false
Website: https://www.visitlisboa.com
---
## To see

- Alfama and the castle
- Belém tower
- LX Factory
`,
    },
  },
  fr: {
    folder: "Voyages",
    database: "Activités",
    columns: { status: "Statut", day: "Jour", cost: "Coût" },
    rows: [
      { title: "Tram 28", status: "Réservé", day: "2027-05-11", cost: 3 },
      { title: "Océanarium", status: "À réserver", day: "2027-05-12", cost: 25 },
      { title: "Soirée fado", status: "À réserver", day: "2027-05-13", cost: 40 },
      { title: "Journée à Sintra", status: "Idée", day: "2027-05-14", cost: 18 },
    ],
    recordNotes: [
      "Réserver en ligne pour éviter la file.",
      "Prévoir deux heures ; le grand aquarium vaut le détour.",
    ],
    search: "fado",
    comment: {
      passage: "une soirée fado",
      text: "On la réserve pour jeudi ? ",
      reply: "Oui, je réserve deux places.",
    },
    daily: {
      title: "Journée à Lisbonne",
      sections: [
        ["Programme", ["Matin : ", "Après-midi : ", "Soir : "]],
        ["Dépenses du jour", []],
        ["Meilleur moment", []],
      ],
    },
    files: {
      "Voyage à Lisbonne.md": `---
title: Voyage à Lisbonne
icon: ✈️
tags: [voyage]
---
Cinq jours à Lisbonne en mai, avec Ana et Tom : trams, azulejos, pâtisseries et une soirée fado.

## Idées

- Monter aux belvédères de l'Alfama au coucher du soleil
- Manger des pastéis de nata à Belém
- Prendre le train pour passer une journée à Sintra

## À faire

- [x] Réserver les vols
- [ ] Trouver un hôtel près de la Baixa
- [ ] Réserver la soirée fado

> [!tip] Passeports
> Vérifier qu'ils sont valides au moins jusqu'en juin.
`,
      "Voyage à Lisbonne/Itinéraire.md": `---
title: Itinéraire
tags: [voyage, à préparer]
---
## Jour 1

Arrivée à midi, installation, puis une première promenade dans la Baixa et le Chiado.

## Jour 2

Le tram 28 le matin, le château, et une soirée fado dans l'Alfama.
`,
      "Voyage à Lisbonne/Budget.md": `---
title: Budget
tags: [à préparer]
---
| Poste | Montant |
| --- | --- |
| Vols | 320 € |
| Hôtel | 450 € |
| Activités | 90 € |
`,
      "Voyage à Lisbonne/Lisbonne.md": `---
title: Lisbonne
icon: 🏙️
tags: [voyage, à préparer]
Nuits: 3
Arrivée: 2027-05-10
Réservé: false
Site: https://www.visitlisboa.com
---
## À voir

- L'Alfama et le château
- La tour de Belém
- LX Factory
`,
    },
  },
};

export function contentOf(lang) {
  return CONTENT[lang];
}

// --- A zip without compression: enough for a handful of text files ---------------

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function crc32(bytes) {
  let crc = 0xffffffff;
  for (const b of bytes) crc = CRC_TABLE[(crc ^ b) & 0xff] ^ (crc >>> 8);
  return (crc ^ 0xffffffff) >>> 0;
}

/** A zip (stored entries, UTF-8 names) of `{ path: text }`. */
export function zip(files) {
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const [path, text] of Object.entries(files)) {
    const name = Buffer.from(path, "utf8");
    const data = Buffer.from(text, "utf8");
    const crc = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0x0800, 6); // UTF-8 names
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(name.length, 26);
    locals.push(local, name, data);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0x0800, 8);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(name.length, 28);
    central.writeUInt32LE(offset, 42);
    centrals.push(central, name);
    offset += local.length + name.length + data.length;
  }
  const size = centrals.reduce((n, b) => n + b.length, 0);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(Object.keys(files).length, 8);
  end.writeUInt16LE(Object.keys(files).length, 10);
  end.writeUInt32LE(size, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, ...centrals, end]);
}
