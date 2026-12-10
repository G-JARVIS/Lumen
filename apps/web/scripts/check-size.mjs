#!/usr/bin/env node
/**
 * Bundle-size gate, run after `vite build` (see the `build` script).
 *
 * Initial JS = the entry script in dist/index.html plus every <link rel="modulepreload"> it
 * declares, i.e. what the browser fetches before the first route renders. Lazy chunks (routes,
 * shell, charts) are checked separately. Sizes are minified bytes; gzip is measured with zlib at
 * level 9 for the report and the initial-JS budget.
 *
 * Budgets live in BUDGETS below. Override one for a negative test with
 *   node scripts/check-size.mjs --entry=100000
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

const BUDGETS = {
  /** The entry chunk (app bootstrap: router config, providers, API client, query setup). */
  entry: 350 * 1024,
  /** Everything fetched before first render, gzipped. */
  initialGzip: 210 * 1024,
  /** Any single lazy chunk (the Analytics route carries Recharts + d3-sankey). */
  lazyChunk: 500 * 1024,
  /** All CSS. */
  css: 80 * 1024,
};

for (const arg of process.argv.slice(2)) {
  const m = /^--(entry|initialGzip|lazyChunk|css)=(\d+)$/.exec(arg);
  if (!m) throw new Error(`unknown argument ${arg}`);
  BUDGETS[m[1]] = Number(m[2]);
}

const dist = fileURLToPath(new URL('../dist/', import.meta.url));
const html = readFileSync(join(dist, 'index.html'), 'utf8');
const attr = (re) => [...html.matchAll(re)].map((m) => m[1].replace(/^\//, ''));
const entry = attr(/<script[^>]+type="module"[^>]+src="([^"]+)"/g);
const preloads = attr(/<link[^>]+rel="modulepreload"[^>]+href="([^"]+)"/g);
if (entry.length !== 1) throw new Error(`expected one entry script, found ${entry.length}`);

const files = (dir) =>
  readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p) : [p];
  });
const all = files(dist).map((p) => relative(dist, p).replace(/\\/g, '/'));
const size = (f) => statSync(join(dist, f)).size;
const gzip = (f) => gzipSync(readFileSync(join(dist, f)), { level: 9 }).length;
const kb = (n) => `${(n / 1024).toFixed(2)} KiB`;

const initial = [...entry, ...preloads];
const lazy = all.filter((f) => f.endsWith('.js') && !initial.includes(f));
const css = all.filter((f) => f.endsWith('.css'));

const failures = [];
const check = (label, value, budget) => {
  const ok = value <= budget;
  if (!ok) failures.push(`${label}: ${kb(value)} > budget ${kb(budget)}`);
  return ok ? 'ok' : 'OVER';
};

console.log('check-size: initial JS (entry + modulepreload)');
let initialGz = 0;
for (const f of initial) {
  const raw = size(f);
  const gz = gzip(f);
  initialGz += gz;
  const tag = f === entry[0] ? `entry  ${check(`entry ${f}`, raw, BUDGETS.entry)}` : 'preload';
  console.log(`  ${kb(raw).padStart(11)}  gzip ${kb(gz).padStart(10)}  ${tag.padEnd(10)} ${f}`);
}
console.log(
  `  initial gzip total ${kb(initialGz)} (budget ${kb(BUDGETS.initialGzip)}) ${check('initial JS gzip', initialGz, BUDGETS.initialGzip)}`,
);

const biggest = lazy.map((f) => [f, size(f)]).sort((a, b) => b[1] - a[1]);
console.log(`check-size: ${lazy.length} lazy chunks, largest:`);
for (const [f, raw] of biggest.slice(0, 5)) {
  console.log(
    `  ${kb(raw).padStart(11)}  gzip ${kb(gzip(f)).padStart(10)}  ${check(`lazy ${f}`, raw, BUDGETS.lazyChunk).padEnd(10)} ${f}`,
  );
}
for (const [f, raw] of biggest.slice(5)) check(`lazy ${f}`, raw, BUDGETS.lazyChunk);

const cssTotal = css.reduce((n, f) => n + size(f), 0);
console.log(
  `check-size: CSS ${kb(cssTotal)} (budget ${kb(BUDGETS.css)}) ${check('CSS', cssTotal, BUDGETS.css)}`,
);

if (failures.length) {
  console.error(`check-size: FAILED\n  ${failures.join('\n  ')}`);
  process.exit(1);
}
console.log('check-size: OK');
