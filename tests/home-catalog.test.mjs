import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import { parse } from 'parse5';

const root = fileURLToPath(new URL('../', import.meta.url));
const walk = function* (node) {
  yield node;
  for (const child of node.childNodes ?? []) yield* walk(child);
};
const attribute = (node, name) => node.attrs?.find(attr => attr.name === name)?.value;

test('the homepage shows the latest catalog work and the archive preserves backdated work', () => {
  const sandbox = mkdtempSync(join(tmpdir(), 'press-home-test-'));
  try {
    for (const entry of ['astro.config.mjs', 'package.json', 'tsconfig.json', 'content', 'public', 'scripts', 'src']) {
      cpSync(join(root, entry), join(sandbox, entry), { recursive: true });
    }
    symlinkSync(join(root, 'node_modules'), join(sandbox, 'node_modules'), 'junction');
    const catalog = join(sandbox, 'content', 'publications.json');
    const works = JSON.parse(readFileSync(catalog, 'utf8'));
    const years = works.map(work => Number(work.publicationDate.slice(0, 4)));
    const newspaper = {
      author: 'Тестовый автор',
      authorRole: 'author',
      publisher: 'Тестовое издание',
      genre: 'Заметка',
      issueNumber: '1',
      pageNumber: [1],
    };
    const recent = {
      ...newspaper, id: 'fixture-recent', slug: 'fixture-recent', title: 'Новая тестовая публикация',
      publicationDate: `${Math.max(...years) + 1}-01-01`,
    };
    const backdated = {
      ...newspaper, id: 'fixture-backdated', slug: 'fixture-backdated', title: 'Архивная тестовая публикация',
      publicationDate: `${Math.min(...years) - 1}-01-01`,
    };
    writeFileSync(catalog, JSON.stringify([...works, backdated, recent]));
    execFileSync(process.execPath, ['scripts/build.mjs'], { cwd: sandbox, timeout: 120_000 });

    const dist = join(sandbox, 'dist');
    const document = parse(readFileSync(join(dist, 'index.html'), 'utf8'));
    const index = [...walk(document)].find(node => attribute(node, 'class') === 'latest-list');
    assert.ok(index);
    const hrefFor = work => `/publications/${work.publicationDate.slice(0, 4)}/${work.slug}/`;
    const latestLinks = [...walk(index)].filter(node => attribute(node, 'class') === 'latest-title')
      .map(node => attribute(node, 'href'));
    const expected = [...works, recent, backdated].filter(work => work.slug !== 'pervyy-shag-k-sluzhbe').sort((a, b) =>
      b.publicationDate.localeCompare(a.publicationDate) || a.slug.localeCompare(b.slug)).slice(0, 7);
    assert.deepEqual(latestLinks, expected.map(hrefFor));
    assert.equal(latestLinks[0], hrefFor(recent));
    const archive = parse(readFileSync(join(dist, 'archive', 'index.html'), 'utf8'));
    const archiveLinks = new Set([...walk(archive)].filter(node => node.tagName === 'a').map(node => attribute(node, 'href')));
    for (const work of [recent, backdated]) {
      assert.ok(archiveLinks.has(hrefFor(work)));
      const article = parse(readFileSync(join(dist, hrefFor(work), 'index.html'), 'utf8'));
      const heading = [...walk(article)].find(node => node.tagName === 'h1');
      assert.ok(heading);
      assert.equal([...walk(heading)].map(node => node.value ?? '').join('').trim(), work.title);
    }
  } finally {
    rmSync(sandbox, { recursive: true, force: true });
  }
});
