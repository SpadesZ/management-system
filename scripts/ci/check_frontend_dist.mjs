// File Path: scripts/ci/check_frontend_dist.mjs
// Timestamp: 2026-12-20T16:00:00+08:00
// Version: v0.2
//
// Smoke check of the BUILT frontend (audit M-3): load dist/index.html and the module entry it
// references into a jsdom window, open "/" without a token, and require that the router lands on
// /login and renders the login form (email + password inputs, login button). Since M1 slice S2 (MS-D25) both
// inputs must start empty: the built page must not carry the seed administrator's login.
// Offline: no backend is needed. Network calls are not expected on the login page; any that are
// made fail harmlessly.
//
// Usage (after `npm run build`, from frontend/): node ../scripts/ci/check_frontend_dist.mjs dist

import { existsSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";

const distDir = path.resolve(process.argv[2] ?? "dist");
const fail = (message) => {
  console.error(`dist check FAILED: ${message}`);
  process.exit(1);
};

const indexPath = path.join(distDir, "index.html");
if (!existsSync(indexPath)) fail(`${indexPath} not found; run npm run build first`);
const html = readFileSync(indexPath, "utf8");

// The entry module is whatever the built index.html references, not a guess from the assets folder.
const entries = [...html.matchAll(/<script[^>]*type="module"[^>]*src="([^"]+)"/g)].map((m) => m[1]);
if (entries.length !== 1) fail(`expected one module script in index.html, found ${entries.length}`);
const entryPath = path.join(distDir, entries[0].replace(/^\//, ""));
if (!existsSync(entryPath)) fail(`entry ${entries[0]} referenced by index.html is missing from dist`);
for (const [, href] of html.matchAll(/<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"/g)) {
  if (!existsSync(path.join(distDir, href.replace(/^\//, "")))) fail(`stylesheet ${href} is missing from dist`);
}

// jsdom is a devDependency of the frontend package that owns this dist folder.
const require = createRequire(path.join(distDir, "..", "package.json"));
const { JSDOM, VirtualConsole } = require("jsdom");

const pageErrors = [];
const virtualConsole = new VirtualConsole();
virtualConsole.on("jsdomError", (error) => pageErrors.push(String(error?.message ?? error)));
const dom = new JSDOM(html, { url: "http://localhost:5173/", pretendToBeVisual: true, virtualConsole });
const win = dom.window;
win.matchMedia ??= () => ({
  matches: false,
  addListener() {},
  removeListener() {},
  addEventListener() {},
  removeEventListener() {},
});
win.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
win.addEventListener("error", (event) => pageErrors.push(String(event?.error?.message ?? event?.message)));

// The bundle is an ES module; run it in Node with the jsdom window as its browser globals.
const globalNames = [
  "window", "document", "navigator", "location", "history", "localStorage", "sessionStorage",
  "HTMLElement", "Element", "Node", "SVGElement", "getComputedStyle", "requestAnimationFrame",
  "cancelAnimationFrame", "MutationObserver", "ResizeObserver", "CustomEvent", "Event", "KeyboardEvent",
  "MouseEvent", "DocumentFragment", "Text", "Comment", "matchMedia", "XMLHttpRequest", "FormData",
];
for (const name of globalNames) {
  Object.defineProperty(globalThis, name, { value: win[name], configurable: true, writable: true });
}
process.on("unhandledRejection", (reason) => {
  // An offline network failure is fine; anything else is reported.
  const message = String(reason?.message ?? reason);
  if (!/network|ECONNREFUSED|fetch failed/i.test(message)) pageErrors.push(`unhandled rejection: ${message}`);
});

if (win.localStorage.getItem("access_token")) fail("test precondition: no token must be stored");
await import(pathToFileURL(entryPath).href);

const deadline = Date.now() + 10000;
const loginForm = () => {
  const items = [...win.document.querySelectorAll("#app form .el-form-item")];
  const byLabel = (label) =>
    items.find((item) => item.querySelector("label")?.textContent?.trim() === label)?.querySelector("input");
  return { email: byLabel("Email"), password: byLabel("Password") };
};
while (Date.now() < deadline) {
  const { email, password } = loginForm();
  if (win.location.pathname === "/login" && email && password) break;
  await new Promise((resolve) => setTimeout(resolve, 100));
}

const { email, password } = loginForm();
const text = win.document.body.textContent.replace(/\s+/g, " ").trim();
const buttons = [...win.document.querySelectorAll("#app button")].map((b) => b.textContent.trim());
console.log(`entry: ${entries[0]}`);
console.log(`final path: ${win.location.pathname}`);
console.log(`email input: ${email ? `type=${email.type}` : "missing"}`);
console.log(`password input: ${password ? `type=${password.type}` : "missing"}`);
console.log(`inputs empty: ${Boolean(email && password && email.value === "" && password.value === "")}`);
console.log(`buttons: ${JSON.stringify(buttons)}`);

if (win.location.pathname !== "/login") fail(`router ended on ${win.location.pathname}, expected /login`);
if (!email) fail("no Email input in the login form");
if (!password || password.type !== "password") fail("no password-type input in the login form");
if (email.value !== "" || password.value !== "") fail("the login form is prefilled (MS-D25)");
if (!text.includes("LLM FinOps")) fail("login card title not rendered");
if (!buttons.includes("登入")) fail("login button not rendered");
if (pageErrors.length) fail(`page errors: ${pageErrors.join(" | ")}`);
console.log("dist check passed: built frontend loads and shows the login page");
process.exit(0);
