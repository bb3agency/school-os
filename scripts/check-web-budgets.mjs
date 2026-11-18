// First-load JavaScript budgets per web route (NFR-PERF-030..032; docs/perf/web-budgets.md).
//
// Reads the manifests `next build` leaves in apps/web/.next (no network, no new dependency):
// a route's first-load JS is the root main files of the build plus every chunk its layouts and
// page need on first paint (entryJSFiles of the route's client reference manifest). Sizes are
// gzip bytes (what crosses a slow office line), measured with node:zlib at level 9.
//
//   node scripts/check-web-budgets.mjs            check against apps/web/perf-budgets.json
//   node scripts/check-web-budgets.mjs --report   also print every route, heaviest first
//   node scripts/check-web-budgets.mjs --update   rewrite the budgets: measured + margin
//   node scripts/check-web-budgets.mjs --json     print the measurements as JSON
//
// Fails when a route is over its budget, when a page has no budget (add it with --update in the
// same change), or when a budgeted route no longer exists (stale entry).
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { runInNewContext } from "node:vm";
import { gzipSync } from "node:zlib";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const WEB = join(ROOT, "apps", "web");
const NEXT = join(WEB, ".next");
const BUDGETS = join(WEB, "perf-budgets.json");
const args = new Set(process.argv.slice(2));

function fail(message) {
  console.error(`check-web-budgets: ${message}`);
  process.exit(2);
}

if (!existsSync(join(NEXT, "build-manifest.json"))) {
  fail("apps/web/.next/build-manifest.json is missing; run `npm run build -w @schoolos/web` first");
}

const buildManifest = JSON.parse(readFileSync(join(NEXT, "build-manifest.json"), "utf8"));
const rootMain = buildManifest.rootMainFiles ?? [];

const sizeCache = new Map();
function gzipSize(file) {
  if (!sizeCache.has(file)) {
    const path = join(NEXT, file.replace(/^\/?_next\//, ""));
    if (!existsSync(path)) fail(`chunk ${file} named by a manifest is missing in .next`);
    sizeCache.set(file, gzipSync(readFileSync(path), { level: 9 }).length);
  }
  return sizeCache.get(file);
}

function* walk(dir) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) yield* walk(path);
    else yield path;
  }
}

// "/[locale]/(school)/students/page" -> "/[locale]/students"; route groups are not in the URL.
function routeOf(key) {
  const path = key
    .replace(/\/page$/, "")
    .split("/")
    .filter((s) => s && !(s.startsWith("(") && s.endsWith(")")))
    .join("/");
  return `/${path}`;
}

function measure() {
  const routes = {};
  for (const file of walk(join(NEXT, "server", "app"))) {
    if (!file.endsWith(`${sep}page_client-reference-manifest.js`)) continue;
    const sandbox = { globalThis: {} };
    sandbox.globalThis = sandbox;
    runInNewContext(readFileSync(file, "utf8"), sandbox, { filename: relative(ROOT, file) });
    for (const [key, manifest] of Object.entries(sandbox.__RSC_MANIFEST ?? {})) {
      const files = new Set(rootMain);
      for (const chunks of Object.values(manifest.entryJSFiles ?? {})) {
        for (const chunk of chunks) files.add(chunk);
      }
      const route = routeOf(key);
      const bytes = [...files].reduce((sum, f) => sum + gzipSize(f), 0);
      // Two segment keys can name one URL only through route groups; keep the heavier one.
      if (!routes[route] || routes[route].bytes < bytes)
        routes[route] = { bytes, chunks: files.size };
    }
  }
  if (Object.keys(routes).length === 0) fail("no page manifests found under .next/server/app");
  return routes;
}

const kb = (n) => (n / 1024).toFixed(1);
const measured = measure();
const sorted = Object.entries(measured).sort((a, b) => b[1].bytes - a[1].bytes);
const shared = rootMain.reduce((sum, f) => sum + gzipSize(f), 0);

if (args.has("--json")) {
  console.log(JSON.stringify({ shared, routes: measured }, null, 2));
  process.exit(0);
}

if (args.has("--update")) {
  const previous = existsSync(BUDGETS) ? JSON.parse(readFileSync(BUDGETS, "utf8")) : {};
  const margin = previous.margin ?? 0.1;
  const routes = {};
  for (const [route, m] of Object.entries(measured).sort(([a], [b]) => a.localeCompare(b))) {
    routes[route] = { measured: m.bytes, budget: Math.ceil(m.bytes * (1 + margin)) };
  }
  const out = {
    $comment:
      "First-load JS per route in gzip bytes (NFR-PERF-030). Budget = measured + margin. Regenerate with `node scripts/check-web-budgets.mjs --update` after `next build`; a raised budget needs a note in the PR (NFR-PERF-032). docs/perf/web-budgets.md.",
    unit: "gzip bytes",
    margin,
    measured_on: new Date().toLocaleDateString("sv"),
    shared: { measured: shared, budget: Math.ceil(shared * (1 + margin)) },
    routes,
  };
  writeFileSync(BUDGETS, `${JSON.stringify(out, null, 2)}\n`);
  console.log(
    `check-web-budgets: wrote ${Object.keys(routes).length} route budgets to ${relative(ROOT, BUDGETS)}`,
  );
  process.exit(0);
}

if (!existsSync(BUDGETS)) fail("apps/web/perf-budgets.json is missing; create it with --update");
const budgets = JSON.parse(readFileSync(BUDGETS, "utf8"));
const problems = [];

if (budgets.shared && shared > budgets.shared.budget) {
  problems.push(`shared root JS over budget, ${kb(shared)} KB > ${kb(budgets.shared.budget)} KB`);
}
for (const [route, m] of sorted) {
  const entry = budgets.routes?.[route];
  if (!entry) problems.push(`${route}: no budget (measured ${kb(m.bytes)} KB); run with --update`);
  else if (m.bytes > entry.budget) {
    problems.push(`${route}: over budget, ${kb(m.bytes)} KB > ${kb(entry.budget)} KB`);
  }
}
for (const route of Object.keys(budgets.routes ?? {})) {
  if (!measured[route]) problems.push(`${route}: budgeted but no longer built (stale entry)`);
}

if (args.has("--report")) {
  console.log(`shared root JS: ${kb(shared)} KB gzip`);
  console.log("| Route | First-load JS (KB gzip) | Budget (KB) |");
  console.log("|---|---|---|");
  for (const [route, m] of sorted) {
    const b = budgets.routes?.[route]?.budget;
    console.log(`| \`${route}\` | ${kb(m.bytes)} | ${b ? kb(b) : "none"} |`);
  }
}

const [heaviest] = sorted;
console.log(
  `check-web-budgets: ${sorted.length} routes, shared ${kb(shared)} KB, heaviest ${heaviest[0]} ${kb(heaviest[1].bytes)} KB (gzip)`,
);
if (problems.length) {
  for (const p of problems) console.error(`  ${p}`);
  process.exit(1);
}
