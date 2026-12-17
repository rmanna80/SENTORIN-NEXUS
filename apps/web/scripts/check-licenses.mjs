// Dependency licensing gate for the web app (ported from Panopticon, D14). Checks every package in the
// production dependency tree against ../../license-policy.json, which the Python check shares.
// Development tools (Vite, ESLint, Playwright, ...) are not shipped and are not checked.
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import process from "node:process";

const root = path.resolve(import.meta.dirname, "..");
const policy = JSON.parse(readFileSync(path.join(root, "..", "..", "license-policy.json"), "utf8"));
const allowed = new Set(policy.allowed);
const copyleft = /\b(A?GPL|LGPL|SSPL|EUPL|OSL|CC-BY-NC|Commons Clause|BUSL)/i;

// Node's resolution, without honoring "exports" maps (which often hide package.json).
function findManifest(name, from) {
  for (let dir = from; ; dir = path.dirname(dir)) {
    const candidate = path.join(dir, "node_modules", name, "package.json");
    if (existsSync(candidate)) return candidate;
    if (path.dirname(dir) === dir) return null;
  }
}

function expressionAllowed(expression) {
  const cleaned = expression.replace(/[()]/g, " ").trim();
  return cleaned
    .split(/\s+AND\s+/)
    .every((term) => term.split(/\s+OR\s+/).some((alternative) => allowed.has(alternative.trim())));
}

// Reviewed entries may end in "*" to cover a family of platform builds (e.g. "npm:@img/sharp-libvips-*").
function reviewedEntry(name) {
  for (const [key, entry] of Object.entries(policy.reviewed ?? {})) {
    if (!key.startsWith("npm:")) continue;
    const pattern = key.slice(4);
    if (pattern === name || (pattern.endsWith("*") && name.startsWith(pattern.slice(0, -1)))) return entry;
  }
  return undefined;
}

const npm = process.platform === "win32" ? "npm.cmd" : "npm";
const tree = JSON.parse(
  execFileSync(npm, ["ls", "--omit=dev", "--all", "--json"], {
    cwd: root,
    encoding: "utf8",
    shell: process.platform === "win32",
  }),
);

const packages = new Map();
(function walk(dependencies, from) {
  for (const [name, node] of Object.entries(dependencies ?? {})) {
    if (packages.has(name)) continue;
    const manifestPath = findManifest(name, from);
    if (manifestPath === null) continue; // an optional package for another platform, not installed here
    const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
    packages.set(name, typeof manifest.license === "string" ? manifest.license : "UNKNOWN");
    walk(node.dependencies, manifestPath === null ? from : path.dirname(manifestPath));
  }
})(tree.dependencies, root);

const problems = [];
for (const [name, license] of [...packages].sort()) {
  if (reviewedEntry(name)) continue;
  if (copyleft.test(license)) problems.push(`${name}: ${license} (copyleft or non-commercial)`);
  else if (!expressionAllowed(license))
    problems.push(`${name}: ${license} (not in the allowed list)`);
}
if (problems.length > 0) {
  for (const problem of problems) console.error(`  ${problem}`);
  console.error(`${problems.length} dependencies need a license review (license-policy.json).`);
  process.exit(1);
}
console.log(`${packages.size} production dependencies checked; all licenses are allowed.`);
