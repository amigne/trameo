/**
 * Has Mozilla sign the Firefox add-on, for a release: Firefox installs no other. The add-on
 * is not listed in the store ("unlisted"): Mozilla checks and signs it, and gives it back.
 *
 *   AMO_JWT_ISSUER=… AMO_JWT_SECRET=… node sign.mjs <add-on.zip> <sources.zip> <signed.xpi>
 *
 * The keys come from https://addons.mozilla.org/developers/addon/api/key/. A version is
 * signed only once: run again for the same version, it sends the sources if Mozilla does not
 * have them, then waits for the first signature.
 * API: https://mozilla.github.io/addons-server/topics/api/addons.html
 */
import { createHmac, randomUUID } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { fileURLToPath } from "node:url";
import { manifest } from "./manifest.mjs";

const API = "https://addons.mozilla.org/api/v5/addons";
const MINUTE = 60_000;

export async function sign({
  addon,
  sources,
  guid,
  version,
  issuer,
  secret,
  every = 5000,
  timeout = 20 * MINUTE,
}) {
  const part = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const authorization = () => {
    const now = Math.floor(Date.now() / 1000);
    const claims = { iss: issuer, jti: randomUUID(), iat: now, exp: now + 240 };
    const signed = `${part({ alg: "HS256", typ: "JWT" })}.${part(claims)}`;
    return `JWT ${signed}.${createHmac("sha256", secret).update(signed).digest("base64url")}`;
  };
  const call = async (method, url, body) => {
    const json = body !== undefined && !(body instanceof FormData);
    const response = await fetch(url, {
      method,
      headers: {
        Authorization: authorization(),
        ...(json ? { "Content-Type": "application/json" } : {}),
      },
      ...(body === undefined ? {} : { body: json ? JSON.stringify(body) : body }),
    });
    if (method === "GET" && response.status === 404) return null;
    if (!response.ok) {
      throw new Error(`${method} ${url}: ${response.status} ${await response.text()}`);
    }
    return response;
  };
  const read = async (url) => (await call("GET", url))?.json() ?? null;
  const until = async (what, attempt) => {
    for (const end = Date.now() + timeout; Date.now() < end; ) {
      const value = await attempt();
      if (value) return value;
      await new Promise((done) => setTimeout(done, every));
    }
    throw new Error(`${what}: no answer from Mozilla in time. Run this again later.`);
  };
  const form = (fields) => {
    const data = new FormData();
    for (const [name, value] of Object.entries(fields)) {
      if (typeof value === "string") data.set(name, value);
      else data.set(name, new Blob([value.content]), value.name);
    }
    return data;
  };

  const address = `${API}/addon/${encodeURIComponent(guid)}`;
  const sendSources = (id) =>
    call("PATCH", `${address}/versions/${id}/`, form({ source: sources }));
  const known = await read(`${address}/versions/${version}/`);
  if (known === null) {
    const sent = await call("POST", `${API}/upload/`, form({ channel: "unlisted", upload: addon }));
    const { uuid } = await sent.json();
    const checked = await until("Validation", async () => {
      const upload = await read(`${API}/upload/${uuid}/`);
      return upload?.processed ? upload : null;
    });
    if (!checked.valid) {
      throw new Error(`Refused by Mozilla: ${JSON.stringify(checked.validation, null, 2)}`);
    }
    // Creates the add-on the first time, then a version of it.
    const made = await (await call("PUT", `${address}/`, { version: { upload: uuid } })).json();
    // Its files are assembled from several: Mozilla asks for the sources, to compare.
    await sendSources(made.version.id);
  } else if (!known.source) {
    // An earlier run stopped before its sources were received (#980). Mozilla may no longer
    // take them once it has checked the version: that must not hold back the signed file.
    await sendSources(known.id).catch((error) =>
      console.warn(`::warning::Sources not sent to Mozilla: ${error.message.split("\n")[0]}`),
    );
  }
  const file = await until("Signature", async () => {
    const found = (await read(`${address}/versions/${version}/`))?.file;
    if (found?.status === "disabled") throw new Error("Rejected by Mozilla: see its account");
    return found?.status === "public" ? found : null;
  });
  const signed = await call("GET", file.url);
  if (!signed) throw new Error(`${file.url}: not found`);
  return Buffer.from(await signed.arrayBuffer());
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [addon, sources, out] = process.argv.slice(2);
  const { AMO_JWT_ISSUER: issuer, AMO_JWT_SECRET: secret } = process.env;
  if (!out || !issuer || !secret) throw new Error("See the top of this file for its arguments");
  const { version: trameo } = JSON.parse(
    readFileSync(new URL("package.json", import.meta.url), "utf8"),
  );
  const { version, browser_specific_settings } = manifest("firefox", trameo);
  const file = (path) => ({ name: basename(path), content: readFileSync(path) });
  writeFileSync(
    out,
    await sign({
      addon: file(addon),
      sources: file(sources),
      guid: browser_specific_settings.gecko.id,
      version,
      issuer,
      secret,
    }),
  );
}
