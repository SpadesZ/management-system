// File Path: scripts/ci/npm_audit_gate.mjs
// Timestamp: 2026-12-11T00:00:00+08:00
// Version: v0.1
//
// Blocking npm audit of production dependencies (audit finding L-3). Runs
// `npm audit --omit=dev --json` in the current directory, prints every advisory, and fails when a
// high or critical advisory is not on the allowlist (registered in docs/Known_Defects.md).
// A failed or unreadable audit also fails.
//
// Usage (from frontend/): node ../scripts/ci/npm_audit_gate.mjs security/npm-audit-allowlist.txt
// NPM_AUDIT_JSON=<file> reads a saved audit result instead of running npm (used for local checks).

import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

const BLOCKING = new Set(["high", "critical"]);
const allowlistPath = process.argv[2];
if (!allowlistPath) {
  console.error("usage: node npm_audit_gate.mjs <allowlist file>");
  process.exit(2);
}
const allowed = new Set(
  readFileSync(allowlistPath, "utf8")
    .split("\n")
    .map((line) => line.replace(/#.*/, "").trim())
    .filter(Boolean),
);

let raw;
if (process.env.NPM_AUDIT_JSON) {
  raw = readFileSync(process.env.NPM_AUDIT_JSON, "utf8");
} else {
  const npm = process.platform === "win32" ? "npm.cmd" : "npm";
  const run = spawnSync(npm, ["audit", "--omit=dev", "--json"], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
  if (run.error) {
    console.error(`npm audit could not run: ${run.error.message}`);
    process.exit(1);
  }
  raw = run.stdout;
}

let report;
try {
  report = JSON.parse(raw);
} catch {
  console.error("npm audit did not return JSON; failing closed.");
  console.error(raw.slice(0, 2000));
  process.exit(1);
}
if (report.error || !report.vulnerabilities || !report.metadata) {
  console.error(`npm audit failed: ${JSON.stringify(report.error ?? report).slice(0, 2000)}`);
  process.exit(1);
}

const advisories = new Map();
for (const [packageName, entry] of Object.entries(report.vulnerabilities)) {
  for (const via of entry.via) {
    if (typeof via !== "object") continue; // transitive pointer to another package
    const id = (via.url ?? "").split("/").pop() || String(via.source);
    advisories.set(`${id} ${packageName}`, { id, packageName, severity: via.severity, title: via.title, range: via.range });
  }
}

console.log(`npm audit --omit=dev: ${JSON.stringify(report.metadata.vulnerabilities)}`);
const blocked = [];
for (const advisory of advisories.values()) {
  const isBlocking = BLOCKING.has(advisory.severity);
  const listed = allowed.has(advisory.id);
  const verdict = !isBlocking ? "reported" : listed ? "allowlisted" : "BLOCKING";
  console.log(`${verdict.padEnd(11)} ${advisory.severity.padEnd(8)} ${advisory.id} ${advisory.packageName} ${advisory.range} ${advisory.title}`);
  if (isBlocking && !listed) blocked.push(advisory.id);
}
if (blocked.length) {
  console.error(
    `New high/critical advisories: ${blocked.join(", ")}. Register them in docs/Known_Defects.md and ` +
      `${allowlistPath}, or upgrade the package.`,
  );
  process.exit(1);
}
console.log("npm audit gate passed: no unregistered high or critical advisory in production dependencies");
