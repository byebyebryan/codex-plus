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

// Give each entry a separate label to exercise paging across project groups.
const manyProjects = execFileSync('python3', ['-B', '-c', `
from codex_plus.reports.catalog import render
print(render([dict(project=f"Set {i}", report_id=f"{i:064x}", title=f"Example {i}",
                   created_at="2030-03-02T12:45:00+00:00", entrypoint="index.html")
              for i in range(20)]).decode())
`], {cwd: path.resolve(__dirname, '..')});

async function check(engine) {
  const browser = await engine.launch();
  try {
    const errors = [];
    async function open(javaScriptEnabled, html = library) {
      const page = await browser.newPage({javaScriptEnabled, viewport: {width: 1200, height: 800}});
      page.on('pageerror', error => errors.push(error.message));
      page.setDefaultTimeout(5000);
      await page.route('**/*', route => {
        const url = route.request().url();
        if (url === root) return route.fulfill({contentType: 'text/html; charset=utf-8', body: html});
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

    const garden = page.locator('#projects a[data-key="p:garden"]');
    const tone = await garden.getAttribute('data-tone');
    assert(tone && tone !== 'neutral');
    assert.equal(await page.locator('.chip').first().getAttribute('data-tone'), tone);
    const views = page.locator('#views');
    await views.getByText('By project').click();
    assert.equal(page.url(), root + '#view=projects');
    assert.equal(await page.locator('#count').textContent(), '6 projects');
    assert.equal(await page.locator('.grouped h3').count(), 6);
    assert.equal(await page.locator('.grouped h3 .chip').first().getAttribute('data-tone'), tone);
    assert.deepEqual((await hrefs()).slice(0, 6), [0, 2, 4, 1, 3, 5].map(i => expected[i]));
    assert.equal(await page.locator('.grouped li').count(), 10);
    assert.match(await page.locator('.entry time').first().innerText(), /2 May 2030 · 10:11 UTC/);
    await query.fill('Result 4');
    const filtered = root + '#view=projects&search=Result+4';
    assert.equal(page.url(), filtered);
    assert.equal(await page.locator('#count').textContent(), '2 projects');
    await page.reload();
    assert.equal(await page.locator('.grouped li').count(), 5);
    await page.getByText('All 4 matches →').click();
    assert.equal(page.url(), root + '#project=garden&view=projects&search=Result+4');
    assert.equal(await items.count(), 4);
    assert.equal(await page.locator('#scope').getAttribute('data-tone'), tone);
    assert.equal(await page.locator('.entry time').first().innerText(), '10:11');
    await page.goBack();
    await page.waitForURL(filtered);
    await views.getByText('Latest').click();
    assert.equal(page.url(), root + '#search=Result+4');
    assert.equal(await items.count(), 6);
    await query.press('Escape');
    await views.getByText('By project').click();
    await page.locator('.grouped h3 a').first().click();
    await page.locator('#clear').click();
    assert.equal(page.url(), root + '#view=projects');
    await checkUsage(page);

    async function fits(tab) {
      const overflows = await tab.evaluate(() => [...document.querySelectorAll(
        'html, .heading, .mast, .usage, #feed, .entry, .chip, .title, h3, .project, #pages'
      )].filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 1)
        .map(el => [el.tagName, el.id, el.className, el.clientWidth, el.scrollWidth]));
      assert.deepEqual(overflows, []);
    }
    for (const width of [320, 390, 752, 753, 929, 1025, 1440]) {
      await page.setViewportSize({width, height: 820});
      await fits(page);
    }
    await views.getByText('Latest').click();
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
      await fits(page);
    }
    await page.goto(root + '#project=absent');
    await page.locator('#empty').waitFor();
    assert.equal(await items.count(), 0);
    await page.locator('#clear').click();
    await page.locator('.chip').first().click();
    assert.equal(page.url(), root + '#project=garden');

    const many = await open(true, manyProjects);
    await many.locator('#views').getByText('By project').click();
    assert.equal(await many.locator('#count').textContent(), '1–18 of 20 projects');
    await many.getByRole('link', {name: 'Next →'}).click();
    assert.equal(many.url(), root + '#view=projects&page=2');
    await many.reload();
    assert.deepEqual(await many.locator('.grouped h3 .chip').allTextContents(), ['Set 1', 'Set 0']);
    await many.locator('#search').fill('no such report');
    assert.equal(await many.locator('.entry').count(), 0);
    assert(await many.locator('#empty').isVisible());
    assert(!(await many.locator('#pages').isVisible()));
    await many.locator('#clear-search').click();
    assert.equal(many.url(), root + '#view=projects');
    await many.close();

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
    await plain.setViewportSize({width: 320, height: 800});
    await fits(plain);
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
