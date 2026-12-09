#!/usr/bin/env node
/**
 * Fails the build when showcase fixtures or dev-only pages reach a production bundle.
 *
 * Needles are every string literal of 10+ characters in src/dev/fixtures (merchant strings,
 * reasons, fixture ids, model names) plus the dev route paths. Each is searched for in every
 * emitted .js/.css/.html file. Usage: node scripts/check-dist.mjs [distDir]
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('..', import.meta.url));
const dist = process.argv[2] ?? join(root, 'dist');
const fixtureDir = join(root, 'src', 'dev', 'fixtures');

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

const needles = new Set(['/dev/components', '/dev/tokens', 'Lumen · /dev/components']);
for (const file of walk(fixtureDir).filter((f) => /\.(ts|tsx)$/.test(f))) {
  const src = readFileSync(file, 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*\/\/.*$/gm, '');
  // Single-line quoted strings, and the static parts of template literals.
  for (const m of src.matchAll(/'([^'\\\r\n]*)'|`([^`\r\n]*)`/g)) {
    for (const part of (m[1] ?? m[2]).split(/\$\{[^}]*\}/)) {
      if (part.trim().length >= 10) needles.add(part);
    }
  }
}
// The fixture id prefix (a UUID family) catches ids even when no long literal survives.
needles.add('00000000-0000-4000-8000-');
// Not fixture data: API enum values (bare identifiers such as "credit_card") are part of the
// contract, date-fns format patterns ("yyyy-MM-dd") are code, and the onboarding form shows
// "e.g. HDFC Savings" as its placeholder.
const SHARED = new Set(['HDFC Savings']);
const DATE_PATTERN = /^[yMdEHhmsSaxX'\-:. T]+$/;
for (const n of [...needles]) {
  if (/^[a-z][a-z0-9_]*$/.test(n) || DATE_PATTERN.test(n) || SHARED.has(n)) needles.delete(n);
}

const files = walk(dist).filter((f) => /\.(js|css|html)$/.test(f));
if (files.length === 0) {
  console.error(`check-dist: no .js/.css/.html files under ${dist}; run vite build first.`);
  process.exit(2);
}

const hits = [];
for (const file of files) {
  const text = readFileSync(file, 'utf8');
  for (const n of needles) if (text.includes(n)) hits.push([relative(dist, file), n]);
}

if (hits.length) {
  console.error(`check-dist: ${hits.length} fixture/dev string(s) found in the production bundle:`);
  for (const [f, n] of hits.slice(0, 20)) console.error(`  ${f}: ${JSON.stringify(n)}`);
  process.exit(1);
}
console.log(
  `check-dist: OK — ${needles.size} fixture/dev strings, ${files.length} files, no matches.`,
);
