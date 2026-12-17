/**
 * The interface's own behaviour, against the seeded server (tests/e2e/serve.py):
 * the new-project page, picking every class at once, a large import in batches, the label buttons,
 * the predictions filter, and a header where nothing overlaps.
 *
 * Any console error, page error or failed request fails the run.
 */
import { chromium } from 'playwright';
import { deflateSync } from 'node:zlib';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'PlaywrightDemo';
const IMPORTED = 300;

const problems = [];
const steps = [];
function step(name, ok, detail = '') {
  steps.push(ok);
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(52)} ${detail}`);
}

/** A tiny valid PNG, different for every seed, so no two files are equal. */
function png(seed) {
  const crcTable = Array.from({ length: 256 }, (_, n) => {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    return c >>> 0;
  });
  const crc = (buf) => {
    let c = 0xffffffff;
    for (const b of buf) c = crcTable[(c ^ b) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  };
  const chunk = (type, data) => {
    const out = Buffer.alloc(12 + data.length);
    out.writeUInt32BE(data.length, 0);
    out.write(type, 4, 'ascii');
    data.copy(out, 8);
    out.writeUInt32BE(crc(out.subarray(4, 8 + data.length)), 8 + data.length);
    return out;
  };
  const size = 16;
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header[8] = 8; header[9] = 2;  // 8-bit RGB
  const rows = Buffer.alloc(size * (1 + size * 3));
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const at = y * (1 + size * 3) + 1 + x * 3;
      rows[at] = (seed * 7 + x) & 0xff; rows[at + 1] = (seed >> 3) & 0xff; rows[at + 2] = (y * 9) & 0xff;
    }
  }
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header), chunk('IDAT', deflateSync(rows)), chunk('IEND', Buffer.alloc(0)),
  ]);
}

const overlaps = (a, b) => a && b && a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

const browser = await chromium.launch();
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
page.on('console', (m) => { if (m.type() === 'error') problems.push(`console: ${m.text()}`); });
page.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
page.on('response', (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.url().replace(BASE, '')}`); });
const api = (path, init) => page.evaluate(async ([p, i]) => {
  const r = await fetch(`/api/v1${p}`, i);
  return r.status === 204 ? null : r.json();
}, [path, init]);

try {
  await page.goto(`${BASE}/auth/login`);
  await page.fill('input[name="identifier"]', 'pwuser');
  await page.fill('input[name="password"]', 'pw-secret');
  await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

  // ------------------------------------------------- 1. the new-project page
  await page.click('#new-project-btn');
  await page.waitForURL(/\/projects\/new$/);
  await page.locator('#task-hero [data-title]', { hasText: 'Object detection' }).waitFor();
  step('"New project" opens its page, object detection chosen',
       (await page.getAttribute('.np-row[data-type="Bounding Box"]', 'aria-pressed')) === 'true');
  step('the breadcrumb leads back to the projects', (await page.textContent('.np-stage .vf-crumbs')).includes('Projects / New project'));
  const muted = await page.$$eval('#new-project video', (videos) => videos.every((v) => v.muted));
  step('every clip on the page is muted', muted);
  step('the "no match" note is hidden while something matches', await page.isHidden('#task-none'));
  step('semantic segmentation can be chosen',
       await page.locator('.np-row[data-type="Semantic Segmentation"]').isEnabled());

  await page.fill('#task-search', 'point cloud');
  const matched = await page.$$eval('.np-row:not([hidden])', (rows) => rows.map((r) => r.dataset.type ?? r.textContent));
  step('the search filters the list as you type', matched.length === 1 && matched[0] === '3D Scene', matched.join(' | '));
  await page.fill('#task-search', 'zzz');
  step('a search with no match says so', await page.isVisible('#task-none'));
  await page.fill('#task-search', '');

  const seen = new Set();
  const hints = new Set();
  const types = await page.$$eval('.np-row[data-type]:not(:disabled)', (rows) => rows.map((r) => r.dataset.type));
  for (const type of types) {
    await page.click(`.np-row[data-type="${type}"]`);
    seen.add(await page.textContent('#task-hero [data-title]'));
    hints.add(await page.textContent('#create-zone [data-formats]'));
  }
  step('each type shows its own preview', seen.size === types.length, `${seen.size}/${types.length}`);
  step('the upload hint follows the type (images, videos, scenes)', hints.size === 3, [...hints].join(' | '));
  await page.click('.np-row[data-type="Video Detection"]');
  step('the frame rate shows for video', await page.isVisible('#fps-option'));
  await page.click('.np-row[data-type="3D Scene"]');
  step('the up axis shows for scenes', await page.isVisible('#up-axis-option') && await page.isHidden('#fps-option'));
  await page.click('.np-row[data-type="Bounding Box"]');
  step('neither shows for images', await page.isHidden('#fps-option') && await page.isHidden('#up-axis-option'));

  await page.focus('.np-row[data-type="Bounding Box"]');
  await page.keyboard.press('ArrowDown');
  step('arrow keys walk the list and choose', (await page.getAttribute('.np-row[data-type="Oriented Bounding Box"]', 'aria-pressed')) === 'true');
  await page.keyboard.press('ArrowUp');

  await page.fill('#class-picker .class-search', 'car');
  await page.click('#class-picker [data-select-all]');
  const picked = await page.inputValue('#class-names');
  step('"Select all" adds every class the filter shows', picked.includes('car') && picked.split(',').length >= 2, picked);
  await page.click('#class-picker [data-clear]');
  step('"Clear" empties the class list', (await page.inputValue('#class-names')) === '');

  step('creating waits for a name, classes and data', await page.isDisabled('#create-btn'));
  await page.fill('#project-name', 'Fresh page');
  await page.fill('#class-names', 'dot');
  await page.setInputFiles('#create-zone input[data-files]',
                           [{ name: 'dot.png', mimeType: 'image/png', buffer: png(9001) }]);
  await page.locator('#create-zone [data-label]', { hasText: /ready to import/ }).waitFor();
  await page.locator('#annotation-summary p').waitFor();
  step('the upload is checked for annotation files', (await page.textContent('#annotation-summary')).includes('unlabelled'));
  const captions = {
    images: [{ id: 1, file_name: 'dot.png' }],
    annotations: [{ id: 1, image_id: 1, caption: 'A dot on a page.' }],
  };
  await page.setInputFiles('#create-zone input[data-files]',
                           [{ name: 'captions.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(captions)) }]);
  await page.locator('#annotation-summary .annotation-ignored', { hasText: 'captions.json' }).waitFor();
  const annotationSummary = await page.textContent('#annotation-summary');
  step('the preview reports a skipped caption file',
       annotationSummary.includes('1 caption entry skipped, no categories'), annotationSummary.trim());
  if (process.env.VF_SHOTS) {
    await page.screenshot({ path: `${process.env.VF_SHOTS}/new-project-desktop.png`, fullPage: true });
    await page.setViewportSize({ width: 420, height: 900 });
    await page.screenshot({ path: `${process.env.VF_SHOTS}/new-project-narrow.png`, fullPage: true });
    await page.locator('#project-form').scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${process.env.VF_SHOTS}/new-project-narrow-form.png` });
    await page.setViewportSize({ width: 1440, height: 900 });
  }
  await page.click('#create-btn');
  const createdDialog = page.locator('dialog.vf-dialog[open]');
  await createdDialog.waitFor();
  step('the project creation reports the skipped annotation file',
       (await createdDialog.textContent()).includes('captions.json: 1 caption entry skipped, no categories'));
  await Promise.all([page.waitForURL(/\/dashboard\/$/), createdDialog.locator('button[type="submit"]').click()]);
  step('the project is created and shown on the dashboard',
       (await page.locator('.project-card', { hasText: 'Fresh page' }).count()) === 1);

  // ------------------------------------- the overview: class balance table
  await page.locator('.project-card', { hasText: PROJECT }).locator('.menu-btn').click();
  await page.locator('.project-card', { hasText: PROJECT }).locator('[data-action="overview"]').click();
  await page.locator('#class-balance .balance-table').waitFor({ timeout: 10000 });
  const balanceRows = await page.$$eval('#class-balance tbody th', (cells) => cells.map((c) => c.firstChild.textContent));
  step('the overview lists every class in a balance table', ['circle', 'square'].every((c) => balanceRows.includes(c)),
       balanceRows.join(', '));
  step('with bars sized by count', (await page.locator('#class-balance .balance-bar > span').count()) === balanceRows.length);
  step('and a summary of how much is labelled', /labelled/.test(await page.locator('#class-balance .vf-hint').first().innerText()));
  await page.click('#overview-modal .close-btn');

  // ---------------------------------------- 2. a large import, in batches
  const before = (await api(`/projects/${PROJECT}/images/counts`)).total;
  let batches = 0;
  page.on('request', (r) => { if (/\/uploads\/[^/]+\/batch$/.test(r.url())) batches += 1; });
  await page.locator('.project-card', { hasText: PROJECT }).locator('.menu-btn').click();
  await page.locator('.project-card', { hasText: PROJECT }).locator('[data-action="import"]').click();
  const files = Array.from({ length: IMPORTED }, (_, i) => ({ name: `bulk${i}.png`, mimeType: 'image/png', buffer: png(i) }));
  await page.setInputFiles('#import-zone [data-files]', files);
  await page.waitForFunction(() => !document.querySelector('#import-modal button[type="submit"]')?.disabled, null, { timeout: 120_000 });
  const label = await page.locator('#import-zone [data-label]').innerText();
  step('upload progress counts files', label.includes(String(IMPORTED)), label);
  step('the files travel in several batches, not one request', batches > 1, `${batches} batches`);
  // A clean import reloads the dashboard: wait for that, as networkidle was reached long before.
  await Promise.all([
    page.waitForEvent('framenavigated', { timeout: 120_000 }),
    page.click('#import-modal button[type="submit"]'),
  ]);
  await page.waitForLoadState('networkidle');
  const after = (await api(`/projects/${PROJECT}/images/counts`)).total;
  step(`all ${IMPORTED} images are imported`, after - before === IMPORTED, `${before} -> ${after}`);

  // --------------------------------------------- the browser stays paged
  await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
  await page.waitForSelector('#image-grid .vb-cell:not(.is-loading)');
  const cells = await page.locator('#image-grid .vb-cell:not([hidden])').count();
  step('the grid renders only what is on screen', cells > 0 && cells < after, `${cells} cells for ${after} images`);
  const thumbs = await page.$$eval('#image-grid .vb-thumb[src]', (imgs) => imgs.every((i) => i.src.includes('/thumbnail')));
  step('the grid shows thumbnails, never originals', thumbs);
  await page.fill('#image-search', 'bulk12');
  // The grid clears while the server answers: wait for the matches themselves, not an empty grid.
  await page.waitForFunction(() => {
    const names = [...document.querySelectorAll('#image-grid .vb-cell:not([hidden]) .vb-f[data-col="filename"]')];
    return names.length > 0 && names.length <= 11
      && names.every((cell) => (cell.textContent ?? '').includes('bulk12'));
  });
  const found = await page.$$eval('#image-grid .vb-cell:not([hidden]) .vb-f[data-col="filename"]', (n) => n.map((e) => e.textContent));
  step('filename search narrows the grid', found.length > 0 && found.every((n) => n.includes('bulk12')), found.slice(0, 3).join(' '));
  await page.fill('#image-search', '');
  await page.waitForTimeout(600);

  // Predictions from two sources on the first image, for the filter below.
  const first = (await api(`/projects/${PROJECT}/images/page?limit=1`)).items[0].filename;
  const put = (predictions, origin) => api(`/projects/${PROJECT}/images/${encodeURIComponent(first)}/predictions`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ predictions, origin, replace: false }),
  });
  await api(`/projects/${PROJECT}/images/${encodeURIComponent(first)}/predictions`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ predictions: [] }),
  });
  const classes = await page.evaluate(() => JSON.parse(document.getElementById('app-config').textContent).classes);
  await put([
    { label: classes[0], bbox: [10, 10, 40, 40], confidence: 0.9 },
    { label: classes[1], bbox: [60, 60, 40, 40], confidence: 0.3 },
  ], 'model:yolo26n');
  await put([{ label: classes[0], bbox: [120, 30, 40, 40], confidence: 0.8 }], 'agent:e2e');

  await page.click('#image-grid .vb-cell >> nth=0');
  await page.waitForFunction(() => /predictions/.test(document.getElementById('annotation-summary')?.textContent ?? ''));

  // ------------------------------------------------- 3. label buttons
  const tag = await page.$eval('#class-tags-container .class-tag', (el) => {
    const s = getComputedStyle(el);
    return { height: el.getBoundingClientRect().height, band: s.borderLeftWidth, colour: s.borderLeftColor, bg: s.backgroundColor };
  });
  step('label buttons are compact', tag.height <= 32, `${tag.height}px`);
  step('the label colour is a solid band, plus a tinted fill', parseFloat(tag.band) >= 4 && tag.bg !== 'rgba(0, 0, 0, 0)', `${tag.band} ${tag.colour} on ${tag.bg}`);
  await page.click('#labeling-canvas', { position: { x: 5, y: 5 } });
  await page.keyboard.press('Control+a');
  await page.keyboard.press('2');
  const selected = await page.$eval('#class-tags-container .class-tag.selected', (el) => el.dataset.class);
  step('number keys pick a label', selected === classes[1], selected);
  await page.fill('#class-search-input', classes[0].slice(0, 3));
  const visible = await page.$$eval('#class-tags-container .class-tag:not([hidden])', (els) => els.map((e) => e.dataset.class));
  step('label search filters the buttons', visible.includes(classes[0]) && !visible.includes(classes[1]), visible.join(','));
  await page.press('#class-search-input', 'Enter');
  const chosen = await page.$eval('#class-tags-container .class-tag.selected', (el) => el.dataset.class);
  step('Enter in the search picks the first match', chosen === classes[0], chosen);
  await page.fill('#class-search-input', '');
  await page.dispatchEvent('#class-search-input', 'input');

  // ------------------------------------------- 4. the predictions filter
  const summary = () => page.locator('#annotation-summary').innerText();
  step('the filter button counts what is shown', (await summary()) === '2 of 3 predictions', await summary());
  await page.click('#prediction-filter-toggle');
  const sources = await page.$$eval('#pf-sources .pf-option', (els) => els.map((e) => e.innerText.replace(/\s+/g, ' ').trim()));
  step('sources are listed with counts', sources.includes('Model 2') && sources.includes('Assistant 1'), sources.join(' | '));
  const classRows = await page.$$eval('#pf-classes .pf-option', (els) => els.map((e) => e.innerText.replace(/\s+/g, ' ').trim()));
  step('classes are listed with counts', classRows.includes(`${classes[0]} 2`) && classRows.includes(`${classes[1]} 1`), classRows.join(' | '));
  await page.locator('#pf-sources .pf-option', { hasText: 'Assistant' }).locator('input').uncheck();
  step('hiding a source hides its predictions', (await summary()) === '1 of 3 predictions', await summary());
  await page.locator('#pf-sources .pf-option', { hasText: 'Assistant' }).locator('input').check();
  await page.locator('#pf-classes .pf-option', { hasText: classes[0] }).locator('input').uncheck();
  step('hiding a class hides its predictions', (await summary()) === '0 of 3 predictions', await summary());
  await page.locator('#pf-classes .pf-option', { hasText: classes[0] }).locator('input').check();
  await page.$eval('#pf-confidence', (el) => { el.value = '0.2'; el.dispatchEvent(new Event('input', { bubbles: true })); });
  step('lowering the confidence shows more', (await summary()) === '3 of 3 predictions', await summary());
  await page.$eval('#pf-confidence', (el) => { el.value = '0.4'; el.dispatchEvent(new Event('input', { bubbles: true })); });
  await page.keyboard.press('Escape');
  step('Escape closes the filter', await page.locator('#prediction-filter-panel').isHidden());

  // ------------------------------------------ 5. nothing overlaps the name
  await page.click('.shortcuts-toggle');
  const box = (sel) => page.locator(sel).boundingBox();
  const name = await box('.image-info-text');
  const card = await box('.shortcuts-content');
  const canvas = await box('#labeling-canvas');
  step('the shortcuts card does not cover the image name', !overlaps(name, card) && card.y >= name.y + name.height, `name=${Math.round(name.y)} card=${Math.round(card.y)}`);
  step('the image header sits above the canvas', name.y + name.height <= canvas.y);
  step('the shortcuts list is filled', (await page.locator('.shortcut-item').count()) > 10);
  await page.keyboard.press('Escape');

  // --------------------------------------------- arrows walk the paged set
  const position = () => page.locator('#image-position').innerText();
  await page.keyboard.press('ArrowRight');
  await page.waitForFunction(() => document.getElementById('image-position').textContent.startsWith('2 /'));
  step('the right arrow opens the next image', (await position()).startsWith('2 /'), await position());
  await page.fill('#image-jump-input', 'bulk250.png');
  await page.press('#image-jump-input', 'Enter');
  await page.waitForFunction(() => document.querySelector('.image-info-text').textContent.startsWith('bulk250.png'));
  step('"Go to file" jumps without the list in memory', true, await position());
} catch (error) {
  step('ran without throwing', false, error.message.split('\n')[0]);
}

console.log('\n--- problems ---\n' + (problems.join('\n') || '  none'));
const failed = steps.filter((ok) => !ok).length;
console.log(`\nRESULT: ${steps.length - failed}/${steps.length} steps passed, ${problems.length} problems`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
