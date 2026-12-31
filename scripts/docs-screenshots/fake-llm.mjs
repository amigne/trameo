/**
 * A stand-in for an OpenAI-compatible model, for the screenshots of the assistant (#77-#80):
 * it lists a chat model and an image model, and streams a fixed answer, a fixed page when
 * asked to write one (with a section for the beach once asked for a change; a database when
 * the request asks for one), or a fixed rewrite of the trip's first paragraph when asked to edit,
 * in the expected language. Images are a drawing of a tram in Lisbon, made here.
 * For semantic search (#121) it also embeds texts by subject, answers from the passages it
 * is given with links to their pages, and writes a page following the template it is given.
 * For the tools of MCP servers (#217) it is also a calendar's MCP server at /mcp, and asks
 * to create an event when a question mentions the calendar.
 * To translate a page (#1017) it knows the texts of the trip, in both languages.
 * It runs next to the disposable Trameo of `run.sh`, never on a real instance.
 */
import { createServer } from "node:http";
import { crc32, deflateSync } from "node:zlib";

const PORT = Number(process.env.PORT ?? 8080);

const ANSWERS = {
  en: [
    "Here is where the trip stands:\n\n",
    "- **Done**: the flights are booked.\n",
    "- **To do**: find a hotel near Baixa and book the fado evening.\n",
    "- **Budget**: 860 € so far (flights 320 €, hotel 450 €, activities 90 €).\n\n",
    "Remember to check that the passports are valid until at least June.",
  ],
  fr: [
    "Voici où en est le voyage :\n\n",
    "- **Fait** : les vols sont réservés.\n",
    "- **À faire** : trouver un hôtel près de la Baixa et réserver la soirée fado.\n",
    "- **Budget** : 860 € pour l'instant (vols 320 €, hôtel 450 €, activités 90 €).\n\n",
    "Pensez à vérifier que les passeports sont valides au moins jusqu'en juin.",
  ],
};

const PAGES = {
  en: [
    "## Documents\n\n",
    "- [ ] Passports, valid until June\n- [ ] Flight tickets\n- [ ] Booking of the hotel\n\n",
    "## Clothes\n\n",
    "- [ ] Comfortable shoes for the hills of Alfama\n- [ ] A light jacket for the evenings\n\n",
    "## Other\n\n",
    "- [ ] Sunscreen\n- [ ] Phone charger and adapter\n",
  ],
  fr: [
    "## Documents\n\n",
    "- [ ] Passeports, valides jusqu'en juin\n- [ ] Billets d'avion\n- [ ] Réservation de l'hôtel\n\n",
    "## Vêtements\n\n",
    "- [ ] Chaussures confortables pour les collines de l'Alfama\n- [ ] Une veste légère pour le soir\n\n",
    "## Divers\n\n",
    "- [ ] Crème solaire\n- [ ] Chargeur de téléphone et adaptateur\n",
  ],
};

// The page again, after the person asked for a section for the beach.
const BEACH = {
  en: [
    "\n## Beach day in Cascais\n\n",
    "- [ ] Swimsuit and towel\n- [ ] Train timetable from Cais do Sodré\n",
  ],
  fr: [
    "\n## Journée à la plage de Cascais\n\n",
    "- [ ] Maillot de bain et serviette\n- [ ] Horaires du train depuis Cais do Sodré\n",
  ],
};

// A database, when the page to write is asked as one (#278).
const DATABASES = {
  en: [
    "```trameo-database\n",
    JSON.stringify({
      name: "Places to visit",
      columns: [
        {
          name: "District",
          type: "select",
          options: [
            { name: "Alfama", color: "orange" },
            { name: "Baixa", color: "blue" },
            { name: "Belém", color: "green" },
          ],
        },
        {
          name: "Status",
          type: "select",
          options: [
            { name: "To see", color: "gray" },
            { name: "Booked", color: "yellow" },
            { name: "Seen", color: "green" },
          ],
        },
        { name: "Price", type: "number", format: "EUR" },
        { name: "People", type: "number" },
        { name: "Total", type: "formula", formula: 'prop("Price") * prop("People")' },
        { name: "Day", type: "date" },
      ],
      rows: [
        {
          title: "Castelo de São Jorge",
          values: {
            District: "Alfama",
            Status: "Booked",
            Price: 15,
            People: 2,
            Day: "2027-05-04",
          },
        },
        {
          title: "Belém Tower",
          values: { District: "Belém", Status: "To see", Price: 10, People: 2 },
        },
        {
          title: "Elevador de Santa Justa",
          values: { District: "Baixa", Status: "Seen", Price: 6, People: 3, Day: "2027-05-03" },
        },
      ],
      view: { type: "board", group: "Status" },
    }),
    "\n```",
  ],
  fr: [
    "```trameo-database\n",
    JSON.stringify({
      name: "Lieux à visiter",
      columns: [
        {
          name: "Quartier",
          type: "select",
          options: [
            { name: "Alfama", color: "orange" },
            { name: "Baixa", color: "blue" },
            { name: "Belém", color: "green" },
          ],
        },
        {
          name: "Statut",
          type: "select",
          options: [
            { name: "À voir", color: "gray" },
            { name: "Réservé", color: "yellow" },
            { name: "Vu", color: "green" },
          ],
        },
        { name: "Prix", type: "number", format: "EUR" },
        { name: "Personnes", type: "number" },
        { name: "Total", type: "formula", formula: 'prop("Prix") * prop("Personnes")' },
        { name: "Jour", type: "date" },
      ],
      rows: [
        {
          title: "Castelo de São Jorge",
          values: {
            Quartier: "Alfama",
            Statut: "Réservé",
            Prix: 15,
            Personnes: 2,
            Jour: "2027-05-04",
          },
        },
        {
          title: "Tour de Belém",
          values: { Quartier: "Belém", Statut: "À voir", Prix: 10, Personnes: 2 },
        },
        {
          title: "Elevador de Santa Justa",
          values: { Quartier: "Baixa", Statut: "Vu", Prix: 6, Personnes: 3, Jour: "2027-05-03" },
        },
      ],
      view: { type: "board", group: "Statut" },
    }),
    "\n```",
  ],
};

// The texts of the page of the trip, to translate it (#1017).
const TRANSLATIONS = [
  ["Trip to Lisbon", "Voyage à Lisbonne"],
  [
    "Five days in Lisbon in May, with Ana and Tom: trams, tiles, pastries and a fado evening.",
    "Cinq jours à Lisbonne en mai, avec Ana et Tom : trams, azulejos, pâtisseries et une soirée fado.",
  ],
  ["Ideas", "Idées"],
  [
    "Walk up to the Alfama viewpoints at sunset",
    "Monter aux belvédères de l'Alfama au coucher du soleil",
  ],
  ["Eat pastéis de nata in Belém", "Manger des pastéis de nata à Belém"],
  ["Take the train to Sintra for a day", "Prendre le train pour passer une journée à Sintra"],
  ["To do", "À faire"],
  ["Book the flights", "Réserver les vols"],
  ["Find a hotel near Baixa", "Trouver un hôtel près de la Baixa"],
  ["Book the fado evening", "Réserver la soirée fado"],
  ["Passports", "Passeports"],
  [
    "Check that they are valid until at least June.",
    "Vérifier qu'ils sont valides au moins jusqu'en juin.",
  ],
];

function translated(request, french) {
  return request.replace(/(<s id="\d+">)(.*?)(<\/s>)/gs, (_all, open, text, close) => {
    const pair = TRANSLATIONS.find((texts) => texts[french ? 0 : 1] === text);
    return `${open}${pair ? pair[french ? 1 : 0] : text}${close}`;
  });
}

const EDITS = {
  en: [
    "A five-day stay in Lisbon in May, with Ana and Tom, ",
    "devoted to its trams, its azulejos, its pastries and an evening of fado.",
  ],
  fr: [
    "Un séjour de cinq jours à Lisbonne en mai, avec Ana et Tom, ",
    "consacré à ses tramways, à ses azulejos, à ses pâtisseries et à une soirée de fado.",
  ],
};

// Words of the same subject share a dimension of the vectors: "concert" is close to "fado".
const SUBJECTS = [
  ["fado", "concert", "music", "musique", "chanson", "soirée", "evening"],
  ["budget", "€", "cost", "coût", "price", "prix"],
  ["tram", "train", "transport", "metro"],
  ["hotel", "hôtel", "night", "nuit", "sleep", "dormir"],
];

function embedding(text) {
  const folded = text.toLowerCase();
  return [
    ...SUBJECTS.map((words) => words.reduce((n, w) => n + folded.split(w).length - 1, 0)),
    0.1,
  ];
}

/** An answer from the passages given: the fado evening, with links to their pages. */
function sourcedAnswer(system, language) {
  const pages = [];
  for (const match of system.matchAll(/<passage page="([^"]+)" title="([^"]+)">/g)) {
    if (!pages.some((p) => p.id === match[1])) pages.push({ id: match[1], title: match[2] });
  }
  const links = pages.slice(0, 2).map((p) => `[${p.title}](page:${p.id})`);
  return language === "fr"
    ? [
        "La soirée fado est prévue le **deuxième jour**, dans l'Alfama, après le tram 28 et le château",
        links[0] ? ` (${links[0]}).` : ".",
        "\n\nElle n'est pas encore réservée",
        links[1] ? ` : c'est dans la liste à faire de ${links[1]}.` : ".",
      ]
    : [
        "The fado evening is planned on **day 2**, in Alfama, after Tram 28 and the castle",
        links[0] ? ` (${links[0]}).` : ".",
        "\n\nIt is not booked yet",
        links[1] ? `: it is on the to-do list of ${links[1]}.` : ".",
      ];
}

// What goes under each heading of the day's template, in order.
const DAY = {
  en: [
    "- Morning: Belém tower and pastéis de nata\n- Afternoon: LX Factory\n- Evening: fado in Alfama\n\n",
    "Tram 3 €, lunch 18 €, fado evening 40 €.\n\n",
    "The view from the Senhora do Monte viewpoint at sunset.\n\n",
  ],
  fr: [
    "- Matin : tour de Belém et pastéis de nata\n- Après-midi : LX Factory\n- Soir : fado dans l'Alfama\n\n",
    "Tram 3 €, déjeuner 18 €, soirée fado 40 €.\n\n",
    "La vue depuis le belvédère de Senhora do Monte au coucher du soleil.\n\n",
  ],
};

/** A page following the template given: its headings, each filled in. */
function templatedPage(system, language) {
  const template = /<template title="[^"]*">\n([\s\S]*?)\n<\/template>/.exec(system)?.[1] ?? "";
  const headings = template.split("\n").filter((line) => line.startsWith("## "));
  return headings.flatMap((heading, i) => [`${heading}\n\n`, DAY[language][i] ?? "\n"]);
}

/** A tram on a street of Lisbon, by the river at sunset: an RGB PNG of `width` × `height`. */
function drawing(width, height) {
  const pixels = Buffer.alloc(width * height * 3);
  const put = (x, y, [r, g, b]) => {
    if (x < 0 || y < 0 || x >= width || y >= height) return;
    const i = (Math.floor(y) * width + Math.floor(x)) * 3;
    pixels[i] = r;
    pixels[i + 1] = g;
    pixels[i + 2] = b;
  };
  const rect = (x0, y0, x1, y1, color) => {
    for (let y = Math.max(0, Math.floor(y0)); y < Math.min(height, y1); y++)
      for (let x = Math.max(0, Math.floor(x0)); x < Math.min(width, x1); x++) put(x, y, color);
  };
  const disc = (cx, cy, radius, color) => {
    for (let y = cy - radius; y <= cy + radius; y++)
      for (let x = cx - radius; x <= cx + radius; x++)
        if ((x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2) put(x, y, color);
  };
  const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
  const W = width / 768;
  // Sky, from blue to peach, and the sun.
  for (let y = 0; y < height; y++)
    rect(0, y, width, y + 1, mix([126, 178, 221], [252, 205, 162], y / (height * 0.62)));
  disc(560 * W, 120 * W, 46 * W, [255, 236, 179]);
  // The river and the far bank.
  rect(0, 250 * W, width, 300 * W, [92, 146, 186]);
  rect(0, 240 * W, width, 252 * W, [166, 154, 160]);
  // Houses climbing the hill: pastel fronts, tiled roofs, windows.
  const fronts = [
    [244, 196, 160],
    [250, 226, 150],
    [173, 207, 214],
    [236, 164, 150],
    [214, 196, 232],
    [248, 240, 228],
  ];
  let x = 0;
  for (let i = 0; x < width; i++) {
    const w = (70 + ((i * 37) % 40)) * W;
    const top = (150 + ((i * 53) % 70) - Math.sin((x / width) * Math.PI) * 50) * W;
    rect(x, top, x + w - 2 * W, 330 * W, fronts[i % fronts.length]);
    rect(x - 3 * W, top - 12 * W, x + w + W, top, [191, 98, 70]);
    for (let wy = top + 16 * W; wy < 300 * W; wy += 34 * W)
      for (let wx = x + 12 * W; wx < x + w - 22 * W; wx += 26 * W)
        rect(wx, wy, wx + 12 * W, wy + 18 * W, [96, 120, 150]);
    x += w;
  }
  // The street, its rails, and the yellow tram.
  rect(0, 330 * W, width, height, [190, 178, 166]);
  for (let y = 330 * W; y < height; y += 18 * W) rect(0, y, width, y + 2 * W, [172, 160, 150]);
  rect(0, 420 * W, width, 425 * W, [120, 112, 108]);
  rect(0, 440 * W, width, 445 * W, [120, 112, 108]);
  const tx = 190 * W;
  rect(tx, 300 * W, tx + 330 * W, 420 * W, [245, 196, 40]);
  rect(tx, 300 * W, tx + 330 * W, 312 * W, [250, 244, 230]);
  rect(tx, 392 * W, tx + 330 * W, 404 * W, [250, 244, 230]);
  for (let wx = tx + 18 * W; wx < tx + 310 * W; wx += 52 * W)
    rect(wx, 322 * W, wx + 38 * W, 360 * W, [70, 92, 120]);
  rect(tx + 160 * W, 250 * W, tx + 163 * W, 300 * W, [80, 80, 80]);
  disc(tx + 60 * W, 424 * W, 16 * W, [60, 60, 64]);
  disc(tx + 270 * W, 424 * W, 16 * W, [60, 60, 64]);
  // PNG: one filter byte per row, then the pixels.
  const rows = Buffer.alloc((width * 3 + 1) * height);
  for (let y = 0; y < height; y++)
    pixels.copy(rows, y * (width * 3 + 1) + 1, y * width * 3, (y + 1) * width * 3);
  const chunk = (kind, data) => {
    const head = Buffer.alloc(8);
    head.writeUInt32BE(data.length, 0);
    head.write(kind, 4, "latin1");
    const tail = Buffer.alloc(4);
    tail.writeUInt32BE(crc32(Buffer.concat([head.subarray(4), data])) >>> 0, 0);
    return Buffer.concat([head, data, tail]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(rows)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

// The calendar's MCP server: two tools, one that only reads.
function mcpResult(message) {
  if (message.method === "initialize")
    return {
      protocolVersion: message.params?.protocolVersion ?? "2025-06-18",
      capabilities: { tools: {} },
      serverInfo: { name: "calendar" },
    };
  if (message.method === "tools/list")
    return {
      tools: [
        {
          name: "next_events",
          title: "Next events",
          description: "The events of the next days.",
          inputSchema: { type: "object", properties: { days: { type: "integer" } } },
          annotations: { readOnlyHint: true },
        },
        {
          name: "create_event",
          title: "Create an event",
          description: "Adds an event to the team calendar.",
          inputSchema: {
            type: "object",
            properties: {
              title: { type: "string" },
              start: { type: "string" },
              duration_minutes: { type: "integer" },
            },
            required: ["title", "start"],
          },
        },
      ],
    };
  if (message.method === "tools/call")
    return { content: [{ type: "text", text: `Created: ${message.params?.arguments?.title}` }] };
  return {};
}

function body(request) {
  return new Promise((resolve) => {
    const parts = [];
    request.on("data", (chunk) => parts.push(chunk));
    request.on("end", () => resolve(Buffer.concat(parts).toString("utf8")));
  });
}

createServer(async (request, response) => {
  if (request.method === "GET" && request.url === "/v1/models") {
    response.writeHead(200, { "content-type": "application/json" });
    response.end(
      JSON.stringify({
        data: [{ id: "qwen3:8b" }, { id: "flux-schnell" }, { id: "nomic-embed-text" }],
      }),
    );
    return;
  }
  if (request.method === "POST" && request.url === "/v1/embeddings") {
    const sent = JSON.parse(await body(request));
    const inputs = Array.isArray(sent.input) ? sent.input : [sent.input];
    response.writeHead(200, { "content-type": "application/json" });
    response.end(
      JSON.stringify({
        data: inputs.map((text, index) => ({ index, embedding: embedding(String(text)) })),
        usage: { prompt_tokens: inputs.reduce((n, t) => n + Math.ceil(String(t).length / 4), 0) },
      }),
    );
    return;
  }
  if (request.method === "POST" && request.url === "/v1/images/generations") {
    const sent = JSON.parse(await body(request));
    const [width, height] = String(sent.size ?? "1536x1024")
      .split("x")
      .map(Number);
    // Drawn at half size: enough for a page, and quick.
    const image = drawing(Math.round(width / 2), Math.round(height / 2));
    await new Promise((resolve) => setTimeout(resolve, 300));
    response.writeHead(200, { "content-type": "application/json" });
    response.end(JSON.stringify({ data: [{ b64_json: image.toString("base64") }] }));
    return;
  }
  if (request.method === "POST" && request.url === "/mcp") {
    const message = JSON.parse(await body(request));
    if (message.id === undefined) {
      response.writeHead(202);
      response.end();
      return;
    }
    response.writeHead(200, { "content-type": "application/json" });
    response.end(JSON.stringify({ jsonrpc: "2.0", id: message.id, result: mcpResult(message) }));
    return;
  }
  if (request.method === "POST" && request.url === "/v1/chat/completions") {
    const sent = JSON.parse(await body(request));
    const last = sent.messages?.at(-1);
    const tool = (sent.tools ?? []).find((t) => t.function?.name?.endsWith("create_event"));
    if (tool && last?.role === "user" && /calendar|agenda/i.test(last.content ?? "")) {
      const french = /agenda/i.test(last.content);
      const args = JSON.stringify({
        title: french ? "Relecture du budget du voyage" : "Review of the trip budget",
        start: "2026-12-18T10:00",
        duration_minutes: 30,
      });
      const call = {
        index: 0,
        id: "call-1",
        function: { name: tool.function.name, arguments: args },
      };
      response.writeHead(200, { "content-type": "text/event-stream" });
      response.write(
        `data: ${JSON.stringify({ choices: [{ delta: { tool_calls: [call] } }] })}\n\n`,
      );
      response.write(
        `data: ${JSON.stringify({ choices: [], usage: { prompt_tokens: 300, completion_tokens: 40 } })}\n\n`,
      );
      response.end("data: [DONE]\n\n");
      return;
    }
    if (last?.role === "tool") {
      const french = /agenda/i.test(
        sent.messages.findLast((m) => m.role === "user")?.content ?? "",
      );
      const text = french
        ? "C'est fait : la relecture du budget est dans l'agenda vendredi à 10 h."
        : "Done: the review of the budget is in the calendar on Friday at 10:00.";
      response.writeHead(200, { "content-type": "text/event-stream" });
      response.write(`data: ${JSON.stringify({ choices: [{ delta: { content: text } }] })}\n\n`);
      response.end("data: [DONE]\n\n");
      return;
    }
    const system = sent.messages?.[0]?.content ?? "";
    const writing = system.includes("writing assistant");
    const editing = system.includes("editing assistant");
    // A text to edit keeps its own language; the other prompts name the language.
    const french = editing
      ? (sent.messages?.[1]?.content ?? "").includes("Lisbonne")
      : system.includes("in French");
    const language = french ? "fr" : "en";
    // A page refined by conversation: the earlier proposal and the remark follow the request.
    const refined = writing && (sent.messages?.length ?? 0) > 2;
    const templated = writing && system.includes("<template");
    const sourced = !writing && !editing && system.includes("<passage");
    const asked = sent.messages?.[1]?.content ?? "";
    const database = writing && /database|base de données/i.test(asked);
    const parts = system.includes("You are a translator")
      ? [translated(asked, system.includes("into French"))]
      : database
        ? DATABASES[language]
        : refined
          ? [...PAGES[language], ...BEACH[language]]
          : templated
            ? templatedPage(system, language)
            : sourced
              ? sourcedAnswer(system, language)
              : (editing ? EDITS : writing ? PAGES : ANSWERS)[language];
    response.writeHead(200, { "content-type": "text/event-stream" });
    for (const part of parts) {
      response.write(`data: ${JSON.stringify({ choices: [{ delta: { content: part } }] })}\n\n`);
      await new Promise((resolve) => setTimeout(resolve, 30));
    }
    const usage = { prompt_tokens: 600, completion_tokens: 80 };
    response.write(`data: ${JSON.stringify({ choices: [], usage })}\n\n`);
    response.end("data: [DONE]\n\n");
    return;
  }
  response.writeHead(404);
  response.end();
}).listen(PORT, "0.0.0.0", () => console.log(`fake model on port ${PORT}`));
