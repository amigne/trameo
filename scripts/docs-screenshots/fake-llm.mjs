/**
 * A stand-in for an OpenAI-compatible model, for the screenshots of the assistant (#77):
 * it lists one model and streams a fixed answer, in the language the prompt asks for.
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
    const parts = system.includes("Answer in French") ? ANSWERS.fr : ANSWERS.en;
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
