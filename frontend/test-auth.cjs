// Run after npm run build. No external accounts or network services are used.
const http = require("node:http");
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { randomUUID } = require("node:crypto");
const { encode } = require("next-auth/jwt");

const site = "http://127.0.0.1:39821";
const secret = randomUUID();
const upstream = http.createServer((req, res) => {
  res.setHeader("content-type", "application/json");
  res.end(JSON.stringify({ path: req.url, user: req.headers["x-askrepo-user"] || null }));
});

async function test() {
  await new Promise(resolve => upstream.listen(0, "127.0.0.1", resolve));
  const server = spawn(process.execPath, [".next/standalone/server.js"], {
    windowsHide: true, stdio: "inherit",
    env: { ...process.env, PORT: "39821", HOSTNAME: "127.0.0.1", NEXTAUTH_URL: site,
      NEXTAUTH_SECRET: secret, ASKREPO_PROXY_TOKEN: randomUUID(),
      GOOGLE_CLIENT_ID: "test", GOOGLE_CLIENT_SECRET: "test", GITHUB_ID: "test", GITHUB_SECRET: "test",
      BACKEND_URL: "http://127.0.0.1:" + upstream.address().port },
  });
  try {
    for (let i = 0; i < 40; i++) {
      if (await fetch(site).catch(() => null)) break;
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    const api = (path, headers = {}, method = "GET") => fetch(site + "/api/" + path, { headers, method });
    const providers = await (await api("auth/providers")).json();
    assert.deepEqual(Object.keys(providers).sort(), ["github", "google"]);
    assert.deepEqual(await (await api("repos")).json(), []);
    assert.equal((await api("repos/1/files")).status, 401);
    const forged = { "x-askrepo-user": "github:123" };
    for (const path of ["repos", "ask/stream", "workspace"]) {
      assert.equal((await api(path, forged, "POST")).status, 401);
    }
    const jwt = await encode({ secret, token: { sub: "google:123" } });
    const headers = { ...forged, cookie: "next-auth.session-token=" + jwt, "x-workspace": "google:123" };
    assert.deepEqual(await (await api("repos", headers)).json(), { path: "/account/repos", user: "google:123" });
    assert.equal((await (await api("repos/1/files", headers)).json()).user, "google:123");
    assert.equal((await (await api("workspace", headers)).json()).user, "google:123");
    assert.equal((await api("workspace", {...headers, "x-workspace": "github:123"})).status, 403);
    assert.equal((await api("repos", {...headers, origin: "https://elsewhere.invalid"}, "POST")).status, 403);
    const link = (token, body, ticket = "") => fetch(site + "/api/connect", {
      method: "POST", body: JSON.stringify(body), headers: { origin: site,
        cookie: "next-auth.session-token=" + token + "; " + ticket, "content-type": "application/json" },
    });
    const begin = { action: "begin", subject: "google:123" };
    assert.equal((await link(jwt, begin)).status, 403);
    const first = await encode({ secret, token: { sub: begin.subject, verifiedEmail: "a@example.org" } });
    const start = await link(first, begin);
    assert.equal(start.status, 200);
    const ticket = start.headers.get("set-cookie").split(";")[0];
    const next = await start.json();
    const second = verifiedEmail => encode({ secret, token: { sub: "github:456", verifiedEmail, signedInAt: Date.now() } });
    assert.equal((await link(await second("b@example.org"), next, ticket)).status, 403);
    const same = await second("a@example.org");
    assert.equal((await link(same, { nonce: "wrong" }, ticket)).status, 403);
    assert.equal((await link(same, next, ticket)).status, 200);
    console.log("Authentication and provider linking smoke checks passed");
  } finally {
    server.kill();
    upstream.close();
  }
}
test().catch(error => { console.error(error); process.exitCode = 1; });
