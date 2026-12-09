// The UI's size budget (Stage 9a, plan decision 6): the shell's JavaScript, the entry and every chunk it imports
// statically, at most 250 KB gzipped. Pages load on demand and are reported, not counted. Run after `npm run build`.
//
// Prints one line for the gate: UI_BUDGET {"shell_js_gzip": ..., "limit": ..., "ok": ...}
import { readFile } from "node:fs/promises";
import { exit } from "node:process";
import { gzipSync } from "node:zlib";

const LIMIT = 250 * 1024;
const dist = new URL("../dist/", import.meta.url);
const manifest = JSON.parse(await readFile(new URL(".vite/manifest.json", dist), "utf8"));
const gzipped = async (file) => gzipSync(await readFile(new URL(file, dist)), { level: 9 }).length;

const entry = Object.values(manifest).find((chunk) => chunk.isEntry);
if (entry === undefined) {
  console.error("no entry chunk in the manifest");
  exit(1);
}
const shell = new Set();
const visit = (key) => {
  const chunk = manifest[key];
  if (chunk === undefined || shell.has(chunk.file)) return;
  shell.add(chunk.file);
  for (const imported of chunk.imports ?? []) visit(imported);
};
visit(Object.keys(manifest).find((key) => manifest[key] === entry));

let shellBytes = 0;
for (const file of shell) shellBytes += await gzipped(file);
const pages = {};
for (const chunk of Object.values(manifest)) {
  if (chunk.isDynamicEntry && !shell.has(chunk.file)) pages[chunk.src ?? chunk.file] = await gzipped(chunk.file);
}
let css = 0;
for (const file of new Set(Object.values(manifest).flatMap((chunk) => chunk.css ?? []))) css += await gzipped(file);

const report = { shell_js_gzip: shellBytes, limit: LIMIT, ok: shellBytes <= LIMIT, css_gzip: css, pages_gzip: pages };
console.warn(`UI_BUDGET ${JSON.stringify(report)}`);
exit(report.ok ? 0 : 1);
