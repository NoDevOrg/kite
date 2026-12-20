// Opens the page in headless Chrome, changes controls and reads the button.
// Set CHROME to the browser's path if it isn't google-chrome.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { extname, join } from "node:path";
import { setTimeout } from "node:timers/promises";

const types = { ".html": "text/html", ".js": "text/javascript", ".wasm": "application/wasm" };
const server = createServer((request, response) => {
  const path = request.url === "/" ? "/index.html" : request.url;
  try {
    const body = readFileSync(join(import.meta.dirname, path));
    response.writeHead(200, { "content-type": types[extname(path)] }).end(body);
  } catch {
    response.writeHead(404).end();
  }
});
await new Promise((done) => server.listen(0, "127.0.0.1", done));

const profile = mkdtempSync(join(tmpdir(), "kite-page-"));
const chrome = spawn(process.env.CHROME ?? "google-chrome",
  ["--headless", "--no-sandbox", "--password-store=basic", // Never wait for the desktop keyring.
    "--remote-debugging-port=0", `--user-data-dir=${profile}`], { stdio: ["ignore", "ignore", "pipe"] });
const closed = new Promise((done) => chrome.on("close", done));

try {
  const address = await new Promise((found, failed) => {
    let log = "";
    chrome.on("error", failed);
    chrome.on("exit", () => failed(new Error(`Chrome stopped: ${log}`)));
    chrome.stderr.on("data", (text) => {
      log += text;
      const match = log.match(/DevTools listening on (ws:\S+)/);
      if (match) found(match[1]);
    });
  });
  const socket = new WebSocket(address);
  await new Promise((opened, failed) => { socket.onopen = opened; socket.onerror = failed; });
  const waiting = new Map();
  socket.onmessage = ({ data }) => {
    const reply = JSON.parse(data);
    waiting.get(reply.id)?.(reply);
  };
  let id = 0;
  const send = async (method, params, sessionId) => {
    const reply = await new Promise((done) => {
      waiting.set(++id, done);
      socket.send(JSON.stringify({ id, method, params, sessionId }));
    });
    assert.ok(!reply.error && !reply.result.exceptionDetails, JSON.stringify(reply));
    return reply.result;
  };
  const url = `http://127.0.0.1:${server.address().port}/`;
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const run = async (expression) =>
    (await send("Runtime.evaluate", { expression, returnByValue: true }, sessionId)).result.value;

  // The button says "Loading" until the module runs. Give it 10 seconds.
  await send("Page.navigate", { url }, sessionId);
  const deadline = Date.now() + 10_000;
  while ((await run(`document.querySelector("button")?.textContent ?? "Loading"`)) === "Loading") {
    assert.ok(Date.now() < deadline, "the page never finished loading");
    await setTimeout(50);
  }
  const check = async (step, control, property, value, total, label, disabled) => {
    if (control) await run(`{
      const control = document.querySelector(${JSON.stringify(control)});
      control[${JSON.stringify(property)}] = ${JSON.stringify(value)};
      control.dispatchEvent(new Event("input", { bubbles: true }));
    }`);
    const got = await run(`[document.querySelector("output").textContent,
      document.querySelector("button").textContent, document.querySelector("button").disabled]`);
    console.log(`${step}: ${JSON.stringify(got)}`);
    assert.deepEqual(got, [total, label, disabled]);
  };
  await check("at launch", null, null, null, "3 items, 1 backordered", "Place order", false);
  await check("a sold-out line", "[aria-label='T-shirt quantity']", "value", "1",
    "4 items, 1 backordered", "Remove sold-out items", true);
  await check("signed out", "[name=signedIn]", "checked", false,
    "4 items, 1 backordered", "Sign in to check out", false);
  console.log("3 page checks passed");
} finally {
  chrome.kill();
  await closed;
  server.close();
  rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
}
