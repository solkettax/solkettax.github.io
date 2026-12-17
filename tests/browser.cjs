/* Снимки закрытого предпросмотра делаем только за пределами проекта. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const host = new URL(process.env.QA_URL || 'http://127.0.0.1:4321/');
assert(['localhost', '127.0.0.1', '[::1]'].includes(host.hostname));
const dst = process.env.QA_SHOTS;
if (dst) {
  fs.mkdirSync(dst, { recursive: true, mode: 0o700 });
  const dir = path.relative(path.resolve(__dirname, '..'), fs.realpathSync(dst));
  assert(dir.startsWith('..' + path.sep) || path.isAbsolute(dir), 'Выберите папку вне проекта');
}
const sizes = [[1920,1080],[1536,864],[1366,768],[1280,800],[1280,720],
  [768,1024],[430,932],[390,844],[360,800]];
const cards = '.results .card:not([hidden]) h2 a';
const errors = [];
const empty = process.argv.includes('--empty');

async function visit(browser, [width, height], js = true) {
  const touch = width <= 768;
  const label = width+'x'+height + (js ? '' : '-noscript');
  const context = await browser.newContext({
    baseURL: host.origin, viewport: {width, height}, isMobile: touch,
    hasTouch: touch, javaScriptEnabled: js, reducedMotion: 'reduce',
    colorScheme: 'light', permissions: ['clipboard-read','clipboard-write']
  });
  await context.route('**/*', route => {
    if (new URL(route.request().url()).origin === host.origin) return route.continue();
    errors.push(label + ' сторонняя загрузка');
    return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  page.on('console', msg => { if (msg.type() === 'error') errors.push(label+' '+msg.text()); });
  page.on('pageerror', err => errors.push(label+' '+err.message));
  page.on('response', r => { if (r.status() >= 400) errors.push(label+' HTTP '+r.status()); });
  const locator = s => page.locator(s);
  const input = locator('input[name=q]');
  const genre = locator('select[name=genre]');
  const act = async target => {
    const link = typeof target === 'string' ? locator(target) : target;
    if (touch) await link.tap();
    else {
      await link.focus();
      await link.press('Enter');
    }
  };
  async function check(name) {
    await page.evaluate(() => document.fonts.ready);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert(overflow <= 1, name+' выход за границы '+overflow);
    if (dst) await page.screenshot({path: path.join(dst, label+'-'+name+'.png')});
  }
  try {
    await page.goto('/');
    await check('home');
    if (!empty && width === 1280 && height === 800) {
      for (const item of [locator('h1').first(), locator('.atlas-heading h2'), page.getByRole('link', {name:'Все публикации'})]) {
        const rect = await item.boundingBox();
        assert(rect && rect.y+rect.height <= height, 'Первый экран');
      }
    }
    if (js) {
      await act('[data-theme-toggle]');
      assert.equal(await locator('html').getAttribute('data-theme'), 'dark');
      await check('dark');
    }
    if (js && !touch) await page.keyboard.press('Control+k');
    else if (touch) await locator('.site-header nav [href="/archive/"]').tap();
    else await locator('.site-header nav [href="/archive/"]').click();
    await page.waitForURL('**/archive/**');
    await page.waitForLoadState('load');
    await check('archive');
    if (js) {
      assert.equal(await locator('html').getAttribute('data-theme'), 'dark');
      if (!touch && !empty) await locator('input[name=q]:focus').waitFor();
      await act('[data-theme-toggle]');
    }
    if (empty) {
      assert.equal(await locator(cards).count(), 0);
    } else if (!js) {
      await locator(cards).first().click();
      await page.waitForURL('**/publications/**');
      await locator('h1').first().waitFor();
      await check('article');
    } else {
      await input.fill('НеСуЩеСтВуЮщИйМатериал987');
      await locator('.empty button').waitFor();
      assert.equal(await locator(cards).count(), 0);
      await act('.empty button');
      await input.fill('Савенко');
      const interview = await genre.locator('option').filter({hasText:/^Интервью$/i}).getAttribute('value');
      await genre.selectOption(interview);
      await page.waitForFunction(() => new URLSearchParams(location.search).has('genre'));
      const results = locator(cards);
      await results.first().waitFor();
      const query = new URL(page.url()).searchParams;
      assert.equal(query.get('q'), 'Савенко');
      await check('filtered');
      await act(results.first());
      await page.waitForURL('**/publications/**');
      await page.waitForLoadState('load');
      await check('article');
      const direct = page.url();
      await act('[data-copy]');
      await page.waitForFunction(async url => await navigator.clipboard.readText() === url, direct);
      if (await locator('#tab-crop').count()) await act('#tab-crop');
      await act('[data-open]');
      await locator('#viewer[open]').waitFor();
      const pic = locator('#viewer img').first();
      await pic.evaluate(el => el.decode());
      const initial = await pic.boundingBox();
      await act('[data-zoom-in]');
      await page.waitForFunction(w => document.querySelector('#viewer img').getBoundingClientRect().width > w, initial.width);
      await check('zoom');
      if (touch) await act('[data-close]');
      else await page.keyboard.press('Escape');
      await locator('#viewer[open]').waitFor({state:'hidden'});
      await locator('[data-open]:focus').waitFor();
      const back = await locator('[data-return]').getAttribute('href');
      assert(back.includes('genre='), 'Потеряны фильтры в ссылке: '+back);
      await act('[data-return]');
      await page.waitForURL('**/archive/**');
      await page.waitForLoadState('load');
      await locator('.results .card h2 a:focus').waitFor();
      assert.equal(await input.inputValue(), 'Савенко');
      assert.equal(await genre.inputValue(), interview);
      await page.goto(direct);
      if (await locator('#tab-crop').count()) await act('#tab-crop');
      await locator('[data-open]').first().waitFor();
    }
    await page.goto('/about/');
    await check('about');
    console.log(label, 'OK');
  } finally {
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM || undefined});
  console.log('Chromium', browser.version());
  try {
    for (const size of sizes) await visit(browser, size);
    for (const size of [[390,844], [1280,800]]) await visit(browser, size, false);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err, errors); process.exitCode = 1; });
