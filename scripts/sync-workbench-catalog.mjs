import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';

// Publishes the Desktop workbench market catalog that G-WORK Desktop reads from
// https://gylai.cggc.cn/index.json. Catalog data belongs to dataelement/awesome-dsh-workbench;
// its CI publishes the probed protocol v2 index, so the default source is that published
// artifact. Pass --source <url|file> to publish a locally probed index instead.
//
// Usage: node scripts/sync-workbench-catalog.mjs [--source <url|file>] [--out <file>]
//
// The catalog stays a static file under the platform public directory: nginx serves it
// before the SPA fallback, and Desktop validates it again on read.

const DEFAULT_SOURCE = 'https://market.dshdesktop.com/index.json';
const DEFAULT_OUT = join(import.meta.dirname, '..', 'src/frontend/platform/public/index.json');
const HTTPS = /^https:\/\/[^\s]+$/;
const CATEGORY = /^[a-z][a-z0-9-]{0,63}$/;
const REPOSITORY_ID = /^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9._-]+$/;
const DISTRIBUTIONS = new Set(['npm', 'github-release', 'github-source']);

function argument(name) {
  const index = process.argv.indexOf(name);
  if (index === -1) return undefined;
  const value = process.argv[index + 1];
  if (!value || value.startsWith('--')) throw new Error(`${name} needs a value`);
  return value;
}

function validate(catalog) {
  if (catalog === null || typeof catalog !== 'object' || Array.isArray(catalog)) throw new Error('catalog must be an object');
  if (catalog.schemaVersion !== 2 || catalog.kind !== 'catalog') throw new Error('unsupported catalog protocol');
  if (!Array.isArray(catalog.categories) || !Array.isArray(catalog.workbenches)) throw new Error('catalog needs categories and workbenches');
  const categories = new Set();
  for (const category of catalog.categories) {
    if (typeof category?.id !== 'string' || !CATEGORY.test(category.id) || typeof category?.name?.zh !== 'string' || !category.name.zh.trim()) {
      throw new Error('invalid catalog category');
    }
    categories.add(category.id);
  }
  const ids = new Set();
  for (const workbench of catalog.workbenches) {
    if (typeof workbench?.id !== 'string' || !REPOSITORY_ID.test(workbench.id) || ids.has(workbench.id)
      || workbench.id.toLowerCase() !== `${workbench.owner}/${workbench.repository}`.toLowerCase()
      || !HTTPS.test(workbench.url ?? '') || !categories.has(workbench.category)
      || typeof workbench.name !== 'string' || !workbench.name.trim()
      || typeof workbench.version !== 'string' || !workbench.version.trim()
      || !DISTRIBUTIONS.has(workbench.distribution?.type) || workbench.distribution.version !== workbench.version
      || !Array.isArray(workbench.screenshots) || workbench.screenshots.length < 1
      || !workbench.screenshots.every(image => HTTPS.test(image?.url ?? ''))) {
      throw new Error(`invalid catalog entry ${String(workbench?.id)}`);
    }
    ids.add(workbench.id);
  }
  return catalog;
}

async function load(source) {
  if (HTTPS.test(source) || source.startsWith('http://')) {
    const response = await fetch(source, { headers: { accept: 'application/json' } });
    if (!response.ok) throw new Error(`${source} returned HTTP ${response.status}`);
    return JSON.parse(await response.text());
  }
  return JSON.parse(await readFile(resolve(source), 'utf8'));
}

const source = argument('--source') ?? DEFAULT_SOURCE;
const out = resolve(argument('--out') ?? DEFAULT_OUT);
const catalog = validate(await load(source));
await mkdir(dirname(out), { recursive: true });
await writeFile(out, `${JSON.stringify(catalog, null, 2)}\n`);
console.log(`published ${catalog.workbenches.length} workbenches from ${source} to ${out}`);
