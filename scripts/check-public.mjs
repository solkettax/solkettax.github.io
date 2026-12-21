/** Контроль публичного формата v1. Не печатаем проверяемые имена и значения в CI. */
import { lstatSync, readFileSync, readdirSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { parse } from 'parse5'
import sharp from 'sharp'
import { newspaperPdf } from './newspaper-pdf.mjs'

const origin = 'https://solkettax.github.io'
const limit = 1_000_000_000
const media = /^\/media\/[\w-]+\.webp$/
const bundle = /^\/_astro\/[\w.-]+\.(?:css|js)$/
const editorialFont = /^\/fonts\/(?:ibm-plex-mono|pt-serif)-(?:LICENSE\.txt|(?:latin|cyrillic)-400-normal\.woff2)$/
const font = /^\/fonts\/(?:manrope|literata)-(?:LICENSE\.txt|(?:latin|cyrillic)-wght-(?:normal|italic)\.woff2)$/
const privateField = /sourceFileId|sourceHash|sourceRevision|sourcePath|detectedSignature|confidence|reviewStatus|extractionMethod|boundingBoxes|manualOverrides|processingErrors|approvalHistory|createdAt|sourceKind|photoBoxes|candidateId|sourceMissing|sourceChanged|needsReview|sourceStatus|revisedAt/i
const secret = /(?:PRIVATE|SECRET)[_ -]?(?:MARKER|SENTINEL|CANARY)|-----BEGIN [\w ]*PRIVATE KEY-----|github_pat_|gh[pousr]_\w{30}|AIza[\w-]{35}|AKIA[A-Z\d]{16}|sk-(?:proj-)?[\w-]{40}/i
const unsafe = /(?:file:\/\/|[a-z]:[\\/](?:Users|Documents|Windows)[\\/]|\/(?:workspace|home|tmp|Users)\/|\b(?:localhost|127\.0\.0\.1|0\.0\.0\.0)\b|(?:drive|docs)\.google\.com|sourceMappingURL\s*=|data:application\/pdf|%PDF-|JVBERi0)/i

function ensure(condition, reason = 'Нарушена схема публикации v1') {
  if (!condition) throw new Error(reason)
}

function scan(text) {
  // Повторная проверка распознаёт экранированные ключи JSON и URL.
  const plain = text.replace(/\\u([\da-f]{4})|\\x([\da-f]{2})|%([\da-f]{2})/gi,
    (_, u, x, p) => String.fromCharCode(parseInt(u ?? x ?? p, 16)))
  ensure(!privateField.test(plain.replace(/[_-]/g, '')), 'Закрытое поле в данных сборки')
  ensure(!secret.test(plain) && !unsafe.test(plain), 'Обнаружены служебные данные')
}

const nonempty = s => typeof s === 'string' && !!s.trim()
const stringArray = a => Array.isArray(a) && a.every(nonempty)
const positive = n => Number.isSafeInteger(n) && n > 0
const exact = (obj, keys) => obj && typeof obj === 'object' && !Array.isArray(obj) &&
  Object.keys(obj).every(k => keys.includes(k))

const required = ['id','slug','title','author','authorRole','publicationDate','publisher','genre']
const optional = ['issueNumber','subtitle','description','content','category','updatedAt']
const arrays = ['coauthors','regions','tags','imageCredits']
const numbers = ['wordCount','characterCount','readingTime']
const fields = [...required,...optional,...arrays,...numbers,'pageNumber','images','publicSourceUrl','newspaperCrop','featured']
const roleLabel = {
  author: 'Автор', coauthor: 'Соавтор', page_editor: 'Подготовка полосы',
  page_coeditor: 'Совместная подготовка полосы', photographer: 'Фотограф',
}
const whitespace = value => value.replace(/\s+/g,' ').trim()
function searchText(work) {
  return whitespace([work.title, work.subtitle, work.description, work.content, work.category,
    work.author, work.coauthors, work.publisher, work.issueNumber, work.tags, work.regions,
    work.genre, roleLabel[work.authorRole]].flat().filter(Boolean).join(' '))
}

export function validateWork(work) {
  ensure(exact(work, fields) && required.every(k => nonempty(work[k])))
  scan(JSON.stringify(work))
  ensure(/^[\w-]+$/.test(work.id) && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(work.slug))
  ensure(Object.hasOwn(roleLabel, work.authorRole))
  const date = work.publicationDate
  ensure(/^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date)) &&
    new Date(date).toISOString().slice(0,10) === date)
  const print = 'issueNumber' in work || 'pageNumber' in work
  if (print) {
    ensure(nonempty(work.issueNumber) && Array.isArray(work.pageNumber) &&
      work.pageNumber.length && work.pageNumber.every(positive))
  } else {
    ensure('publicSourceUrl' in work && !('content' in work) &&
      !('newspaperCrop' in work) && !('images' in work), 'Онлайн-карточке нужна ссылка на оригинал')
  }
  for (const k of optional) if (k in work) ensure(typeof work[k] === 'string')
  for (const k of arrays) if (k in work) ensure(stringArray(work[k]))
  for (const k of numbers) if (k in work) ensure(positive(work[k]) || work[k] === 0)
  if ('featured' in work) ensure(typeof work.featured === 'boolean')
  if ('newspaperCrop' in work) ensure(nonempty(work.newspaperCrop) && media.test(work.newspaperCrop))
  if ('images' in work) {
    ensure(Array.isArray(work.images))
    for (const img of work.images) {
      ensure(exact(img, ['src','alt','caption']) && nonempty(img.src) && media.test(img.src) && nonempty(img.alt))
      if ('caption' in img) ensure(typeof img.caption === 'string')
    }
  }
  if ('publicSourceUrl' in work) {
    const url = work.publicSourceUrl
    ensure(nonempty(url) && /^https:\/\/(?:[a-z0-9-]+\.)+[a-z]{2,}(?:\/|$)/.test(url) &&
      !/[?#\s\\]/.test(url) && URL.canParse(url))
    const {hostname, username, password} = new URL(url)
    ensure(!username && !password && /\.[a-z-]+$/.test(hostname) &&
      !/\.(?:local|localhost|internal|lan|home)$/.test(hostname) &&
      !/(^|\.)(?:googleusercontent\.com|googleapis\.com|drive\.google\.com|docs\.google\.com)$/.test(hostname))
  }
  return work
}

// Перечень получаем до чтения файлов. Блокируем в том числе ссылки, сокеты и разреженные файлы > 1 ГБ.
function inventory(root) {
  const files = new Set()
  let bytes = 0
  function visit(path) {
    const full = join(root, path)
    const stat = lstatSync(full)
    ensure(!stat.isSymbolicLink(), 'Символическая ссылка')
    if (stat.isDirectory()) {
      for (const entry of readdirSync(full)) {
        ensure(/^[a-z0-9_][a-z0-9_.-]*$/i.test(entry), 'Недопустимое имя')
        visit(path + '/' + entry)
      }
    } else {
      ensure(stat.isFile() && stat.nlink === 1, 'Недопустимый тип файла или жёсткая ссылка')
      bytes += stat.size
      ensure(bytes <= limit, 'Объём превышает 1 ГБ')
      files.add(path)
    }
  }
  visit('')
  return {files, bytes}
}

function checkWebP(buf) {
  // Pillow создаёт одиночный непрозрачный кадр. Запрещены добавочные блоки EXIF, XMP, ICC и хвостовые данные.
  const kind = buf.toString('latin1',12,16)
  ensure(buf.length >= 25 && buf.toString('latin1',0,4) === 'RIFF' &&
    buf.toString('latin1',8,12) === 'WEBP' && buf.readUInt32LE(4) + 8 === buf.length &&
    (kind === 'VP8 ' && buf.toString('hex',23,26) === '9d012a' || kind === 'VP8L' && buf[20] === 0x2f) &&
    buf.readUInt32LE(16) + (buf[16] & 1) + 20 === buf.length, 'Файл не является одиночным WebP без метаданных')
  ensure(!secret.test(buf.toString('latin1')), 'Секретная метка в изображении')
}

function sameFiles(actual, expected) {
  ensure(actual.size === expected.size && [...actual].every(f => expected.has(f)), 'Лишний или отсутствующий файл')
}

export function validateContent(root = 'content') {
  const { files } = inventory(root)
  const expected = new Set(['/publications.json'])
  const raw = readFileSync(join(root, 'publications.json'), 'utf8')
  scan(raw)
  let works
  try { works = JSON.parse(raw) }
  catch { throw new Error('Неверный формат JSON в каталоге') }
  ensure(Array.isArray(works))
  const ids = new Set(), urls = new Set()
  for (const work of works) {
    validateWork(work)
    ensure(!ids.has(work.id) && !urls.has(route(work)), 'Повтор идентификатора или адреса')
    ids.add(work.id)
    urls.add(route(work))
    for (const image of work.images ?? []) expected.add(image.src)
    if (work.newspaperCrop) expected.add(work.newspaperCrop)
  }
  sameFiles(files, expected)
  for (const f of files) if (media.test(f)) checkWebP(readFileSync(join(root, f)))
  return works
}

const route = w => '/publications/' + w.publicationDate.slice(0,4) + '/' + w.slug + '/index.html'
const decoder = new TextDecoder('utf-8', { fatal: true })

export async function checkPublic(dist = 'dist', content = 'content') {
  const works = validateContent(content)
  const { files, bytes } = inventory(dist)
  const icons = new Map([['/favicon-32.png', 32], ['/apple-touch-icon.png', 180]])
  const allowed = new Set(['/index.html','/archive/index.html','/statistics/index.html','/about/index.html','/404.html',
    '/favicon.svg',...icons.keys(),'/robots.txt','/sitemap.xml',...works.map(route)])
  const external = new Set()
  const index = new Set(works.map(searchText))
  const derivatives = new Map()
  const pdfs = new Map()
  for (const f of files) if (font.test(f) || editorialFont.test(f)) allowed.add(f)
  for (const work of works) {
    if (work.publicSourceUrl) external.add(new URL(work.publicSourceUrl).href)
    for (const image of work.images ?? []) allowed.add(image.src)
    if (work.newspaperCrop) {
      allowed.add(work.newspaperCrop)
      const target = work.newspaperCrop.replace(/\.webp$/, '.pdf')
      allowed.add(target)
      pdfs.set(target, work.newspaperCrop)
    }
  }

  // Миниатюра допустима лишь для включённого в экспорт снимка и должна совпасть с повторным рендером.
  for (const f of allowed) if (media.test(f)) {
    for (const width of [480, 960]) {
      const thumbnail = f.replace(/\.webp$/, '-' + width + '.webp')
      if (files.has(thumbnail) && !allowed.has(thumbnail)) derivatives.set(thumbnail, {original: f, width})
    }
  }

  function link(value, base, isAnchor = false) {
    scan(value)
    ensure(URL.canParse(value, origin + base), 'Некорректная ссылка')
    const url = new URL(value, origin + base)
    if (isAnchor && external.has(url.href)) return
    ensure(url.origin === origin && !url.username && !url.password, 'Неодобренная внешняя ссылка')
    const target = url.pathname.endsWith('/') ? url.pathname + 'index.html' : url.pathname
    ensure(files.has(target), 'Ссылка ведёт за пределы сборки')
    if (bundle.test(target) || derivatives.has(target)) allowed.add(target)
  }

  function css(source, base) {
    for (const [,value] of source.matchAll(/url\(\s*["']?([^)"'\s]+)["']?\s*\)/gi)) link(value,base)
  }

  function html(node, base) {
    const attrs = Object.fromEntries((node.attrs ?? []).map(a => [a.name, a.value]))
    ensure(!['iframe','object','embed','base'].includes(node.tagName), 'Встроенное содержимое')
    for (const [k,v] of Object.entries(attrs)) {
      scan(v)
      ensure(!/^on[a-z]/i.test(k), 'Обработчик в разметке')
      if (['href','src','data-src','action','poster'].includes(k)) link(v, base, node.tagName === 'a')
      if (k === 'srcset') for (const src of v.split(',')) link(src.trim().split(/\s/)[0],base)
      if (k === 'style') css(v,base)
    }
    if ('data-text' in attrs) ensure(base === '/archive/index.html' &&
      index.has(whitespace(attrs['data-text'])), 'Лишний текст в поисковом индексе')
    if (node.tagName === 'script' && attrs.type === 'application/ld+json') {
      let ld
      try { ld = JSON.parse(node.childNodes.map(n => n.value).join('')) }
      catch { throw new Error('Неверные структурированные данные') }
      function inspect(obj) {
        for (const [k,v] of Object.entries(obj)) {
          if (v && typeof v === 'object') inspect(v)
          else if (['@id', 'image', 'url'].includes(k)) link(v,base)
          else if (k === '@context') ensure(v === 'https://schema.org')
        }
      }
      inspect(ld)
    }
    if (attrs.property === 'og:image' || attrs.property === 'og:url') link(attrs.content,base)
    if (node.tagName === 'style') css(node.childNodes.map(n => n.value).join(''),base)
    if (node.nodeName === '#text') scan(node.value)
    for (const child of node.childNodes ?? []) html(child,base)
    if (node.content) html(node.content,base)
  }

  // Set обходится с добавлением достижимых зависимостей без принятия произвольных файлов в _astro.
  for (const f of allowed) {
    ensure(files.has(f), 'Отсутствует обязательный файл')
    const data = readFileSync(join(dist, f))
    if (pdfs.has(f)) {
      ensure(data.equals(await newspaperPdf(join(content, pdfs.get(f)))), 'PDF отличается от разрешённой вырезки')
      continue
    }
    if (derivatives.has(f)) {
      const { derive } = await import('./derive.mjs')
      const { original, width } = derivatives.get(f)
      const input = join(content, original)
      checkWebP(data)
      ensure((await sharp(input).metadata()).width > width &&
        data.equals(await derive(input,width)), 'Неодобренная миниатюра')
      continue
    }
    if (font.test(f) || editorialFont.test(f)) {
      ensure(data.equals(readFileSync(new URL('../public' + f, import.meta.url))), 'Шрифт или лицензия подменены')
    }
    if (media.test(f)) {
      ensure(data.equals(readFileSync(join(content, f))), 'Изображение отличается от одобренного')
      continue
    }
    if (f.endsWith('.woff2')) {
      ensure(data.toString('latin1',0,4) === 'wOF2' && data.readUInt32BE(8) === data.length, 'Неверный шрифт')
      continue
    }
    if (icons.has(f)) {
      const size = icons.get(f)
      const { format, width, height } = await sharp(data).metadata()
      ensure(format === 'png' && width === size && height === size &&
        data.equals(readFileSync(new URL('../public' + f, import.meta.url))), 'Иконка отличается от разрешённого PNG')
      continue
    }
    const text = decoder.decode(data)
    scan(text)
    if (f.endsWith('.html')) html(parse(text),f)
    if (f.endsWith('.css')) css(text,f)
    if (f.endsWith('.js') || f.endsWith('.html')) {
      for (const [,ref] of text.matchAll(/["']((?:\/_astro\/|\.\/)[\w.-]+\.(?:css|js))["']/g)) link(ref,f)
    }
    if (f === '/sitemap.xml') for (const [,loc] of text.matchAll(/<loc>(.*?)<\/loc>/gs)) link(loc.trim(),f)
    if (f === '/robots.txt') for (const [,url] of text.matchAll(/^Sitemap:\s*(\S+)/gim)) link(url,f)
    if (f === '/favicon.svg') ensure(!/<script|<foreignObject|\bon\w+\s*=|\bhref\s*=/i.test(text),'Активное содержимое SVG')
  }
  sameFiles(files, allowed)
  return { files: files.size, bytes, publications: works.length }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    console.log('Состав сборки проверен', await checkPublic(process.argv[2], process.argv[3]))
  } catch (error) {
    console.error('Выпуск остановлен.', error.constructor === Error ? error.message : 'Ошибка чтения или формата данных.')
    process.exitCode = 1
  }
}
