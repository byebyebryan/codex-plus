// Optional browser qualification. Uses an installed Playwright and fully local fixtures.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const playwright = require('playwright');

const root = 'http://fixture.invalid/team/reports/';
const library = execFileSync('python3', ['-B', '-c', `
from codex_plus.reports.catalog import render
records = []
for i in range(45):
    record = {
        "report_id": f"{i:064x}",
        "created_at": f"2030-05-02T10:11:00.{i:06d}+00:00",
        "entrypoint": "part 1/index.html",
        "title": "Result " + str(i),
        "project": ["garden", "atlas"][i % 2],
    }
    records.append(record)
records[0].update(project=None)
records[1].update(project="Uncategorized")
records[2].update(project="North & South + 原型", title="Survey <strong>test</strong>",
                  expires_at="2031-01-01T00:00:00+00:00")
records[3].update(project="x"*128, title="y"*256)
print(render(records, max_age_days=14, usage=(7 * 1024**3, 10 * 1024**3, 1000)).decode())
`], {cwd: path.resolve(__dirname, '..')});

async function check(engine) {
  const browser = await engine.launch();
  try {
    const errors = [];
    async function open(javaScriptEnabled) {
      const page = await browser.newPage({javaScriptEnabled, viewport: {width: 1200, height: 800}});
      page.on('pageerror', error => errors.push(error.message));
      page.setDefaultTimeout(5000);
      await page.route('**/*', route => {
        const url = route.request().url();
        if (url === root) return route.fulfill({contentType: 'text/html; charset=utf-8', body: library});
        if (url.startsWith(root)) return route.fulfill({contentType: 'text/html', body: '<h1>Report</h1>'});
        errors.push('Unexpected external request');
        return route.abort();
      });
      await page.goto(root);
      return page;
    }
    const page = await open(true);
    async function checkUsage(tab) {
      const meters = tab.getByRole('meter');
      assert.deepEqual(await meters.evaluateAll(list => list.map(m =>
        [m.getAttribute('aria-label'), m.value, m.max, m.getAttribute('aria-valuetext')])),
        [['Storage', 7 * 1024**3, 10 * 1024**3, '7 GiB / 10 GiB'], ['Reports', 45, 1000, '45 / 1,000']]);
      for (const m of await meters.all()) {
        assert(await m.isVisible());
        assert((await m.boundingBox()).height >= 4);
      }
    }
    await checkUsage(page);
    const items = page.locator('.entry .title');
    const project = page.locator('#project');
    const query = page.locator('#search');
    const next = page.getByRole('link', {name: 'Next →'});
    const hrefs = () => items.evaluateAll(list => list.map(a => a.href));
    const expected = Array.from({length: 45}, (_, i) =>
      root + (44 - i).toString(16).padStart(64, '0') + '/part%201/');
    const ordered = await hrefs();
    while (await next.count()) {
      await next.click();
      ordered.push(...await hrefs());
    }
    assert.deepEqual(ordered, expected);
    await page.locator('#projects a[data-key="p:garden"]').click();
    assert.equal(page.url(), root + '#project=garden');
    await next.click();
    const second = page.url();
    assert.equal(second, root + '#project=garden&page=2');
    await items.first().click();
    await page.goBack();
    await page.waitForURL(second);
    assert.equal(await items.count(), 3);
    await page.goBack();
    await page.waitForURL(root + '#project=garden');
    assert.equal(await items.count(), 18);
    await page.keyboard.press('/');
    assert(await query.evaluate(el => document.activeElement === el));
    await query.fill('Result 4');
    assert.equal(page.url(), root + '#project=garden&search=Result+4');
    await page.reload();
    assert.equal(await items.count(), 4);
    await query.press('Escape');
    assert.equal(page.url(), root + '#project=garden');
    assert.equal(await query.inputValue(), '');
    assert.equal(await items.count(), 18);
    await page.locator('#clear').click();
    assert.equal(page.url(), root);
    await page.selectOption('#sort', 'size');
    assert.equal(await page.locator('#projects a').nth(1).getAttribute('data-key'), 'p:garden');
    await page.selectOption('#sort', 'recent');
    assert.equal(await page.locator('#projects a').nth(2).getAttribute('data-key'), 'p:atlas');
    await page.selectOption('#sort', 'name');
    assert.equal(await page.locator('#projects a').nth(1).getAttribute('data-key'), 'p:atlas');

    await page.setViewportSize({width: 360, height: 800});
    assert(await project.isVisible());
    await project.selectOption('u:');
    assert.equal(page.url(), root + '#uncategorized=1');
    assert.equal(await items.first().innerText(), 'Result 0');
    await project.selectOption('p:Uncategorized');
    assert.equal(await items.first().innerText(), 'Result 1');
    await project.selectOption('p:North & South + 原型');
    assert.equal(new URLSearchParams(page.url().split('#')[1]).get('project'), 'North & South + 原型');
    assert.equal(await items.first().innerText(), 'Survey <strong>test</strong>');
    assert(await page.locator('.expires').isVisible());
    await project.selectOption('p:' + 'x'.repeat(128));
    for (const width of [320, 390, 752, 753, 920, 940, 1056, 1057, 1400]) {
      await page.setViewportSize({width, height: 840});
      await checkUsage(page);
      assert.equal(await project.isVisible(), width <= 752);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    await page.goto(root + '#project=absent');
    await page.locator('#empty').waitFor();
    assert.equal(await items.count(), 0);
    await page.locator('#clear').click();
    await page.locator('.chip').first().click();
    assert.equal(page.url(), root + '#project=garden');

    const plain = await open(false);
    await checkUsage(plain);
    assert.deepEqual((await plain.locator('.title').evaluateAll(all => all.map(a => a.href))).sort(),
                     expected.slice().sort());
    await plain.locator('#projects a[data-key="p:garden"]').click();
    assert.equal(await plain.locator('section:target').getAttribute('data-project'), 'p:garden');
    await plain.goto(root + '#project=' + encodeURIComponent('North & South + 原型'));
    assert.equal(await plain.locator('a:target').textContent(), 'North & South + 原型');
    await plain.goto(root + '#uncategorized=1');
    assert.equal(await plain.locator('a:target').textContent(), 'Uncategorized (no project)');
    assert.deepEqual(errors, []);
    console.log(engine.name(), 'catalog navigation passed');
  } finally {
    await browser.close();
  }
}

(async () => {
  for (const name of process.argv.length > 2 ? process.argv.slice(2) : ['chromium']) {
    await check(playwright[name]);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
