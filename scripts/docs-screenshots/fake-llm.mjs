/**
 * A stand-in for an OpenAI-compatible model, for the screenshots of the assistant (#77, #78):
 * it lists one model and streams a fixed answer, a fixed page when asked to write one, or a
 * fixed rewrite of the trip's first paragraph when asked to edit, in the expected language.
 * It runs next to the disposable Trameo of `run.sh`, never on a real instance.
 */
import { createServer } from "node:http";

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
    response.end(JSON.stringify({ data: [{ id: "qwen3:8b" }] }));
    return;
  }
  if (request.method === "POST" && request.url === "/v1/chat/completions") {
    const sent = JSON.parse(await body(request));
    const system = sent.messages?.[0]?.content ?? "";
    const writing = system.includes("writing assistant");
    const editing = system.includes("editing assistant");
    // A text to edit keeps its own language; the other prompts name the language.
    const french = editing
      ? (sent.messages?.[1]?.content ?? "").includes("Lisbonne")
      : system.includes("in French");
    const parts = (editing ? EDITS : writing ? PAGES : ANSWERS)[french ? "fr" : "en"];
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
