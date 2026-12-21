import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, writeFileSync, rmSync, truncateSync, linkSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { spawnSync } from 'node:child_process'
import sharp from 'sharp'
import { checkPublic, validateWork } from '../scripts/check-public.mjs'
import { derive } from '../scripts/derive.mjs'
import { newspaperPdf } from '../scripts/newspaper-pdf.mjs'

const card = {
  id: 'public-id', slug: 'old-bridge', title: 'Старый мост', author: 'Автор',
  authorRole: 'author', publicationDate: '2026-03-19', publisher: 'Газета',
  issueNumber: '22', pageNumber: [2,3], genre: 'Очерк',
}
const image = { src: '/media/photo.webp', alt: 'Мост' }
const page = 'publications/2026/old-bridge/index.html'

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'press-check-'))
  t.after(() => rmSync(root, {recursive: true, force: true}))
  const content = join(root, 'content'), dist = join(root, 'dist')
  function write(path, data, base = dist) {
    const file = join(base, path)
    mkdirSync(dirname(file), {recursive: true})
    writeFileSync(file, data)
    return file
  }
  function exportCard(...works) {
    write('publications.json', JSON.stringify(works), content)
  }
  exportCard(card)
  for (const f of ['index.html','about/index.html','archive/index.html','statistics/index.html','404.html',page])
    write(f, '<!doctype html><a href="/archive/">Архив</a>')
  write('favicon.svg', '<svg></svg>')
  for (const icon of ["favicon-32.png", "apple-touch-icon.png"])
    write(icon, readFileSync(new URL("../public/" + icon, import.meta.url)))
  write('robots.txt', 'Sitemap: https://solkettax.github.io/sitemap.xml')
  write('sitemap.xml','<urlset><url><loc>https://solkettax.github.io/</loc></url></urlset>')
  return { write, dist, content, exportCard, check: () => checkPublic(dist,content) }
}

test('Схема v1 проверяет все уровни, имена полей и тип участия', () => {
  for (const fields of [
    {sourcePath:'hidden'}, {unexpected:1}, {authorRole:'mention'}, {authorRole:'unknown'},
    {publicationDate:'2026-02-31'}, {slug:'../work'}, {pageNumber:[0]},
    {images:[{...image, sourceFileId: 'private'}]}, {images:[{...image, src:'/media/../file.webp'}]},
    {coauthors:[{name:'Автор'}]}, {newspaperCrop:'/page.pdf'}, {content:'PRIVATE_CANARY'},
  ]) assert.throws(() => validateWork({...card, ...fields}))
})

test('У источника должен быть публичный HTTPS-адрес', () => {
  for (const publicSourceUrl of ['file:///notes', 'http://example.org','https://drive.google.com/folder',
    'https://localhost', 'https://reader@example.org/', 'https://192.168.1.1/', 'https://example.org/file?apikey=sample', 'javascript:void 0'])
    assert.throws(() => validateWork({...card, publicSourceUrl}))
  validateWork({...card, publicSourceUrl:'https://example.org/issue.pdf'})
})

test('Карточка без закрытого текста и фото, одобренная внешняя ссылка', async t => {
  const {check,write,exportCard} = fixture(t)
  write(page,'<a href="https://example.org/issue.pdf">Номер</a>')
  await assert.rejects(check(), /внешняя ссылка/)
  exportCard({...card, publicSourceUrl:'https://example.org/issue.pdf'})
  assert.equal((await check()).publications, 1)
  exportCard(card,card)
  await assert.rejects(check(), /Повтор/)
})

test('Отсечение закрытого поля, метки, ссылок, карты исходников и поискового индекса', async t => {
  const {check,write} = fixture(t)
  for (const fragment of ['<script type="application/json">{"sourceHash":"x"}</script>',
    '<div data-x="source&#80;ath"></div>', '<b>PRIVATE_CANARY</b>', '<a href="/draft.pdf">Ссылка</a>',
    '<img data-src="/media/private.webp">', '<script type="application/ld+json">{"image":"/draft.webp"}</script>',
    '<article data-text="лишний текст из черновика"></article>',
    '<img srcset="/media/private-480.webp 480w">', '<script>//# sourceMappingURL=test.map</script>']) {
    write('archive/index.html',fragment)
    await assert.rejects(check())
  }
  write('archive/index.html','<script type="module" src="/_astro/app.js"></script>')
  write('_astro/app.js',String.raw`var meta={"source\u0046ileId":"x"}`)
  await assert.rejects(check(), /Закрытое поле/)
  write('_astro/app.js','export {}')
  await check()
  for (const file of ['draft.pdf','search.json','_astro/app.js.map','_astro/unreferenced.js',
    'media/blocked.webp','media/blocked-480.webp','publications/2026/rejected/index.html']) {
    const path = write(file, 'лишние данные')
    await assert.rejects(check(), /Лишний/)
    rmSync(path)
  }
})

test('Даже допустимый по имени WebP проверяется по источнику и производным файлам', async t => {
  const {check,write,content,exportCard} = fixture(t)
  const data = await sharp({create:{width:520,height:240,channels:3,background:'white'}}).webp().toBuffer()
  const original = write(image.src,data,content)
  await assert.rejects(check(), /Лишний/)
  exportCard({...card, images:[image]})
  write(page,'<img src="/media/photo.webp" srcset="/media/photo-480.webp 480w">')
  write(image.src,data)
  write('/media/photo-480.webp',data)
  await assert.rejects(check(), /миниатюра/)
  write('/media/photo-480.webp',await derive(original,480))
  await check()
  write(image.src,'другой файл')
  await assert.rejects(check(), /отличается/)
  write(image.src,await sharp(data).withMetadata().webp().toBuffer(),content)
  await assert.rejects(check(), /метаданных/)
})

test('PDF создаётся только из разрешённой газетной вырезки', async t => {
  const {check,write,content,exportCard} = fixture(t)
  const crop = '/media/clipping.webp'
  const pdf = '/media/clipping.pdf'
  const data = await sharp({create:{width:40,height:30,channels:3,background:'white'}}).webp().toBuffer()
  const original = write(crop,data,content)
  exportCard({...card, newspaperCrop:crop})
  write(crop,data)
  write(page,'<a href="/media/clipping.pdf">PDF</a>')
  write(pdf,await newspaperPdf(original))
  assert.equal((await check()).publications, 1)
  write(pdf,'%PDF-посторонний файл')
  await assert.rejects(check(), /PDF отличается/)
  write(pdf,await newspaperPdf(original))
  write('original.pdf','%PDF-исходный файл',content)
  await assert.rejects(check(), /Лишний/)
})

test('Проверка лимита до чтения, запрет жёстких ссылок', async t => {
  const {check,dist,write} = fixture(t)
  const path = write('big', '')
  truncateSync(path,1_000_000_001)
  await assert.rejects(check(), /1 ГБ/)
  rmSync(path)
  linkSync(join(dist,page),path)
  await assert.rejects(check(), /ссылка/)
})

test('CLI скрывает имя лишнего файла и ошибки с фрагментами JSON', t => {
  const {dist,content,write} = fixture(t)
  for (const path of ['publications.json','PRIVATE_CANARY']) {
    write(path, 'PRIVATE_CANARY', content)
    const result = spawnSync(process.execPath,['scripts/check-public.mjs',dist,content],{encoding:'utf8'})
    assert.equal(result.status,1)
    assert.doesNotMatch(result.stdout + result.stderr,/PRIVATE_CANARY/)
    write('publications.json', JSON.stringify([card]), content)
  }
})

test('Онлайн-материал экспортирует только карточку со ссылкой', () => {
  const { issueNumber, pageNumber, ...online } = card
  const work = {...online, publicSourceUrl:'https://example.org/article'}
  validateWork(work)
  for(const variant of [
    online, {...work, issueNumber}, {...work, pageNumber},
    {...work, content:'Черновик'}, {...work, images:[image]}, {...work, newspaperCrop:image.src},
  ]) assert.throws(() => validateWork(variant))
})
