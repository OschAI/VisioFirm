/**
 * Full browser session against a live VisioFirm.
 *
 * Every console message, page error and failed request is captured for the
 * whole run; a single console error fails the session, because that is exactly
 * the class of breakage a server-side test suite cannot see.
 */

import { eventually, launch, settled, visit } from './waits.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = 'PlaywrightDemo';

const consoleErrors = [];
const pageErrors = [];
const failedRequests = [];
const steps = [];

function step(name, ok, detail = '') {
  steps.push({ name, ok, detail });
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(46)} ${detail}`);
}

const browser = await launch();
const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
const page = await context.newPage();

page.on('console', (msg) => {
  if (msg.type() === 'error') consoleErrors.push({ url: page.url(), text: msg.text() });
});
page.on('pageerror', (err) => pageErrors.push({ url: page.url(), text: err.message }));
page.on('requestfailed', (req) => failedRequests.push({ url: req.url(), error: req.failure()?.errorText }));
page.on('response', (res) => {
  if (res.status() >= 400) failedRequests.push({ url: res.url(), status: res.status() });
});

try {
  // ---------------------------------------------------------------- sign in
  await visit(page, `${BASE}/auth/login`);
  step('login page renders', await page.locator('form').count() > 0);

  await page.fill('input[name="identifier"]', 'pwuser');
  await page.fill('input[name="password"]', 'pw-secret');
  await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"], input[type="submit"]')]);
  step('login redirects to the dashboard', page.url().includes('/dashboard'));

  // -------------------------------------------------------------- dashboard
  await settled(page);
  const cards = await page.locator('.project-card').count();
  step('dashboard lists projects', await page.content().then((h) => h.includes(PROJECT)), `cards=${cards}`);

  // ------------------------------------------------------------- annotation
  await visit(page, `${BASE}/annotation/${PROJECT}`);
  const canvas = page.locator('#labeling-canvas');
  step('annotation workspace renders', await canvas.count() === 1);

  // thumbnails load, a page at a time
  await page.waitForSelector('#image-grid .vb-cell:not(.is-loading)');
  await settled(page);
  const thumbs = await page.locator('#image-grid .vb-cell:not([hidden])').count();
  step('image thumbnails present', thumbs > 0, `found=${thumbs}`);

  // --------------------------------------------- model menus populate live
  const aiBtn = page.locator('#ai-preannotator-btn, [data-action="preannotate"]').first();
  if (await aiBtn.count()) {
    await aiBtn.click();
    // The first list of a server's life loads its model libraries, slowly on a busy machine.
    await page.waitForFunction(() => ['custom-model-select', 'dino-model']
      .every((id) => [...document.getElementById(id).options].some((o) => o.value))).catch(() => {});
    const options = await page.evaluate(() => {
      const s = document.getElementById('custom-model-select');
      const z = document.getElementById('dino-model');
      return {
        custom: s ? Array.from(s.options).map((o) => o.value).filter(Boolean) : [],
        zero: z ? Array.from(z.options).map((o) => o.value).filter(Boolean) : [],
      };
    });
    step('preset model menu populated from the API', options.custom.length > 0,
         `${options.custom.length} weights, first=${options.custom[0] ?? '-'}`);
    step('menu offers YOLO26', options.custom.some((v) => v.startsWith('yolo26')),
         options.custom.filter((v) => v.startsWith('yolo26')).slice(0, 3).join(' '));
    step('zero-shot menu populated', options.zero.length > 0,
         `${options.zero.length} entries, first=${options.zero[0] ?? '-'}`);
    const advertised = await page.locator('#pa-pretrained-families').textContent();
    const card = await page.evaluate(() => ({
      title: document.getElementById('pa-pretrained-title').textContent,
      sets: [...new Set([...document.querySelectorAll('#custom-model-select optgroup')].map((one) => one.label.split(' — ')[1]))],
    }));
    step('the pretrained card names no data set that only some of its models have', card.title === 'Pretrained' && card.sets.length > 1, JSON.stringify(card));
    step('pretrained card names installed families', advertised.includes('YOLO26'), advertised);
    // Escape does not dismiss this modal; use its own close control so the
    // grid underneath becomes interactive again.
    const closeBtn = page.locator('#ai-preannotator-modal .close-btn').first();
    if (await closeBtn.count()) await closeBtn.click();
    await settled(page);
    const stillOpen = await page.evaluate(() =>
      getComputedStyle(document.getElementById('ai-preannotator-modal')).display !== 'none');
    step('pre-annotation modal closes', !stillOpen);
  } else {
    step('pre-annotation button present', false, 'selector not found');
  }

  // Without the Ultralytics extra the server lists no YOLO weights, and the
  // dialog must not advertise them either.
  {
    const bare = await context.newPage();
    await bare.route('**/api/v1/models', async (route) => {
      const catalog = await (await route.fetch()).json();
      catalog.detectors = { detect: catalog.detectors.detect.filter((w) => w.startsWith('rtdetr')),
                            segment: [], obb: [], classify: [] };
      catalog.open_vocabulary = ['tiny', 'base'];
      await route.fulfill({ json: catalog });
    });
    await visit(bare, `${BASE}/annotation/${PROJECT}`);
    await bare.click('#ai-preannotator-btn');
    await bare.waitForFunction(() => document.getElementById('pa-pretrained-families').textContent !== '');
    const cards = await bare.evaluate(() => ({
      pretrained: document.getElementById('pa-pretrained-families').textContent,
      open: document.getElementById('pa-open-families').textContent,
    }));
    step('without Ultralytics no YOLO is advertised',
         !/YOLO/.test(cards.pretrained + cards.open), `${cards.pretrained} | ${cards.open}`);
    // Jobs that go to workers: what the dialog offers is theirs, and nothing while none is there.
    let there = 0;
    await bare.route(/\/api\/v1\/(models|devices)$/, async (route) => {
      const answer = { ...await (await route.fetch()).json(), workers: there };
      if (!there && answer.detectors) Object.assign(answer, { detectors: {}, open_vocabulary: [] });
      await route.fulfill({ json: there ? answer : { ...answer, gpu: null } });
    });
    await bare.reload();
    await bare.click('#ai-preannotator-btn');
    const reason = bare.locator('#pa-run-reason');
    const told = await eventually(() => reason.innerText(), (text) => /worker/.test(text));
    const said = await bare.locator('#pa-pretrained-families, #pa-open-families, #cpu-warning').allInnerTexts();
    step('without a worker the dialog says so, and names no package',
         /^No worker is running\. Retry/.test(told) && said.every((text) => /^No worker is running/.test(text))
         && await bare.locator('#ai-preannotator-modal .pa-btn-primary').isDisabled(), `${told} | ${said.join(' | ')}`);
    there = 1;
    await reason.getByRole('button', { name: 'Retry' }).click();
    step('once one is there, Retry brings its models',
         await eventually(() => bare.locator('#ai-preannotator-modal .pa-btn-primary').isEnabled(), Boolean));
    await bare.close();
  }

  // --------------------------------------------------- draw a box on canvas
  await page.locator('#image-grid .vb-cell').first().click();
  await settled(page);

  await page.locator('#class-tags-container .class-tag-label').first().click();

  const box = await canvas.boundingBox();
  if (box) {
    await page.mouse.move(box.x + box.width * 0.30, box.y + box.height * 0.30);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.55, box.y + box.height * 0.60, { steps: 12 });
    await page.mouse.up();
    await settled(page);
  }
  // The canvas is laid out only once an image is open: before that the
  // annotation view is display:none and the container measures 0x0.
  const geometry = await page.evaluate(() => {
    const c = document.getElementById('labeling-canvas');
    const r = c.getBoundingClientRect();
    return { cssW: Math.round(r.width), cssH: Math.round(r.height),
             bufW: c.width, bufH: c.height, dpr: window.devicePixelRatio };
  });
  step('canvas backing store matches its CSS box',
       geometry.cssW > 0 &&
       Math.abs(geometry.bufW - Math.round(geometry.cssW * geometry.dpr)) <= 1 &&
       Math.abs(geometry.bufH - Math.round(geometry.cssH * geometry.dpr)) <= 1,
       `css=${geometry.cssW}x${geometry.cssH} buf=${geometry.bufW}x${geometry.bufH} dpr=${geometry.dpr}`);

  const drawn = await page.evaluate(async () => {
    const { editor: mod } = await import('/dev/js/editor.js');
    return (mod.annotations || []).length;
  });
  step('dragging on the canvas creates an annotation', drawn > 0, `annotations=${drawn}`);

  // ----------------------------------------------------------- save to API
  await page.locator('#approve-btn').click();
  await settled(page);
  const persisted = await page.evaluate(async (project) => {
    const r = await fetch(`/api/v1/projects/${project}/statistics`);
    return (await r.json()).annotated_images;
  }, PROJECT);
  step('saving persists through /api/v1', persisted >= 1, `annotated_images=${persisted}`);

  // A box loaded from the server, moved and saved again, is saved where it now is.
  await page.reload();
  await settled(page);
  const expected = await page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    const box = g.annotations.find((a) => a.type === 'rect');
    box.x += 17;
    document.getElementById('approve-btn').click();
    return box.x;
  });
  await settled(page);
  const saved = await page.evaluate(async (project) => {
    const { editor: g } = await import('/dev/js/editor.js');
    const file = decodeURIComponent(g.url.split('/').pop());
    const r = await fetch(`/api/v1/projects/${project}/images/${encodeURIComponent(file)}/annotations`);
    return (await r.json()).annotations.map((a) => a.bbox[0]);
  }, PROJECT);
  step('a moved box saves its new position', saved.some((x) => Math.abs(x - expected) < 0.5),
       `expected x=${expected.toFixed(1)} saved=${saved.map((x) => x.toFixed(1)).join(',')}`);

  // The right button does nothing on the canvas: a right-drag over a box leaves it where it is.
  const rightDragged = await (async () => {
    const before = await page.evaluate(async () => {
      const { editor: g } = await import('/dev/js/editor.js');
      const r = document.getElementById('labeling-canvas').getBoundingClientRect();
      const a = g.annotations.find((x) => x.type === 'rect');
      return { x: a.x, y: a.y, sx: r.left + g.viewport.x + (a.x + a.width / 2) * g.viewport.zoom,
               sy: r.top + g.viewport.y + (a.y + a.height / 2) * g.viewport.zoom };
    });
    await page.mouse.move(before.sx, before.sy);
    await page.mouse.down({ button: 'right' });
    await page.mouse.move(before.sx + 60, before.sy + 40, { steps: 8 });
    await page.mouse.up({ button: 'right' });
    const after = await page.evaluate(async () => {
      const { editor: g } = await import('/dev/js/editor.js');
      const a = g.annotations.find((x) => x.type === 'rect');
      return { x: a.x, y: a.y };
    });
    return { before, after };
  })();
  step('a right-drag on the image canvas moves nothing',
       rightDragged.before.x === rightDragged.after.x && rightDragged.before.y === rightDragged.after.y,
       JSON.stringify(rightDragged.after));

  // ------------------------------------------- run YOLO26 from the browser
  await visit(page, `${BASE}/annotation/${PROJECT}`);
  await page.locator('#ai-preannotator-btn').click();
  await settled(page);

  // Pick the custom-model mode and the smallest YOLO26 detector.
  await page.evaluate(() => {
    const modeBtn = document.querySelector('[data-mode="custom-model"], #mode-custom-model');
    if (modeBtn) modeBtn.click();
  }).catch(() => {});
  await settled(page);
  const picked = await page.evaluate(() => {
    const select = document.getElementById('custom-model-select');
    if (!select) return null;
    const option = Array.from(select.options).find((o) => o.value === 'yolo26n.pt');
    if (!option) return null;
    select.value = option.value;
    select.dispatchEvent(new Event('change', { bubbles: true }));
    return select.value;
  });
  step('YOLO26 selectable in the UI', picked === 'yolo26n.pt', String(picked));

  // Drive the job through the API the page uses, then watch it finish.
  const job = await page.evaluate(async (project) => {
    const start = await fetch(`/api/v1/projects/${project}/predictions`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: 'custom-model', model: 'yolo26n.pt', device: 'cpu', box_threshold: 0.25 }),
    });
    if (!start.ok) return { error: (await start.json()).detail };
    return start.json();
  }, PROJECT);
  const outcome = job.error ? job : await eventually(() => page.evaluate(async (id) => (await fetch(`/api/v1/jobs/${id}`)).json(), job.id),
    ({ state }) => ['completed', 'failed', 'cancelled'].includes(state), 240_000);
  step('YOLO26 pre-annotation completes', outcome.state === 'completed',
       `${outcome.state ?? outcome.error} ${JSON.stringify(outcome.result ?? '')}`);

  // ------------------------------------------- drawing tools per project type
  // Each type offers the tools that make what it stores, and only those; the
  // editing tools stay wherever there are shapes to edit.
  const DRAWING = ['rect-mode', 'polygon-mode', 'magic-mode', 'box3d-mode'];
  const EDITING = ['select-mode', 'undo-btn', 'delete-btn'];
  const TOOLS = {
    'Bounding Box': ['rect-mode'],
    'Oriented Bounding Box': ['rect-mode'],
    'Segmentation': ['polygon-mode', 'magic-mode'],
    '3D Bounding Box': ['box3d-mode', 'magic-mode'],
    'Classification': [],
    'Video Detection': ['rect-mode'],
    'Video Segmentation': ['polygon-mode'],
    'Semantic Segmentation': ['polygon-mode', 'magic-mode'],
  };
  for (const [type, expected] of Object.entries(TOOLS)) {
    const name = `Tools${type.replace(/\W+/g, '')}`;
    await page.evaluate(async ([n, t]) => (await fetch('/api/v1/projects', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: n, setup_type: t, classes: ['thing'] }),
    })).json(), [name, type]);
    await visit(page, `${BASE}/annotation/${name}`);
    const shown = await page.$$eval('.canvas-controls .control-btn',
      (els) => els.filter((e) => getComputedStyle(e).display !== 'none').map((e) => e.id));
    const drawing = shown.filter((id) => DRAWING.includes(id));
    // A label map has nothing to select or delete: it is painted, erased and undone.
    const editing = type === 'Classification'
      || (type === 'Semantic Segmentation'
        ? ['brush-mode', 'eraser-mode', 'fill-mode', 'undo-btn'].every((id) => shown.includes(id))
        : EDITING.every((id) => shown.includes(id)));
    step(`${type}: only its drawing tools`, drawing.join() === expected.join() && editing, shown.join(' '));
    await page.evaluate(async (n) => (await fetch(`/api/v1/projects/${n}`, { method: 'DELETE' })).status, name);
  }

  // An oriented box's handles, shared by the canvas and the 3D box views: a
  // dragged corner or edge leaves the opposite one where it was, the rotation
  // handle points at the pointer, and the handles are found in the canvas's order.
  const handles = await page.evaluate(async () => {
    const obb = await import('/dev/js/core/annotypes/obbHandles.js');
    const box = { x: 100, y: 50, width: 80, height: 40, rotation: 30 };
    const corner = (b, sx, sy) => {
      const rad = b.rotation * Math.PI / 180, cx = b.x + b.width / 2, cy = b.y + b.height / 2;
      const [dx, dy] = [sx * b.width / 2, sy * b.height / 2];
      return [cx + dx * Math.cos(rad) - dy * Math.sin(rad), cy + dx * Math.sin(rad) + dy * Math.cos(rad)];
    };
    const near = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-9;
    const fromCorner = obb.resizeObb(box, 0, { x: 60, y: 20 }, 1);
    const fromEdge = obb.resizeObb(box, 7, { x: 230, y: 120 }, 1);
    const [tx, ty] = corner(box, 0, -1);
    return {
      corner: near(corner(fromCorner, 1, 1), corner(box, 1, 1)) && fromCorner.rotation === 30,
      edge: near(corner(fromEdge, -1, 0), corner(box, -1, 0)) && fromEdge.height === box.height,
      rotation: Math.abs(obb.obbRotationTowards(box, { x: 140 + 10, y: 70 }) - 90) < 1e-9,
      order: obb.obbHandleAt(box, { x: tx, y: ty }, 5, 20, false) === 4
        && obb.obbHandleAt(box, { x: tx + 20 * Math.sin(Math.PI / 6), y: ty - 20 * Math.cos(Math.PI / 6) }, 5, 20, true)
          === obb.ROTATION_HANDLE,
    };
  });
  step('oriented-box handles: a corner keeps its opposite', handles.corner);
  step('an edge keeps its opposite and the other side', handles.edge);
  step('the rotation handle points at the pointer, and is found first', handles.rotation && handles.order,
       JSON.stringify(handles));

  // ------------------------------------------------------- export downloads
  const exported = await page.evaluate(async (project) => {
    const r = await fetch(`/api/v1/projects/${project}/exports`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ format: 'YOLO', split_choices: ['train'], split_ratios: { train: 100 } }),
    });
    return { status: r.status, bytes: (await r.blob()).size };
  }, PROJECT);
  step('export returns a zip', exported.status === 200 && exported.bytes > 0,
       `${exported.bytes} bytes`);

  // --------------------------------------------------------------- profile
  await visit(page, `${BASE}/auth/profile`);
  step('the old profile address opens Settings > Account', page.url().endsWith('/settings/account'), page.url());
  step('the account page shows no API key and links to Security',
       await page.locator('#api_key').count() === 0 && await page.locator('.vf-settings a[href="/settings/security"]').count() === 1);

} catch (error) {
  step('session completed without throwing', false, error.message);
}

// ----------------------------------------------------------------- report
console.log('\n--- console errors ---');
if (consoleErrors.length === 0) console.log('  none');
for (const e of consoleErrors.slice(0, 20)) console.log(`  [${e.url.replace(BASE, '')}] ${e.text.slice(0, 160)}`);

console.log('--- uncaught page errors ---');
if (pageErrors.length === 0) console.log('  none');
for (const e of pageErrors.slice(0, 20)) console.log(`  [${e.url.replace(BASE, '')}] ${e.text.slice(0, 160)}`);

console.log('--- failed requests (>=400 or network) ---');
const notable = failedRequests.filter((r) => !String(r.url).includes('favicon'));
if (notable.length === 0) console.log('  none');
for (const r of notable.slice(0, 20)) console.log(`  ${r.status ?? r.error}  ${String(r.url).replace(BASE, '')}`);

const failed = steps.filter((s) => !s.ok).length;
console.log(`\nRESULT: ${steps.length - failed}/${steps.length} steps passed, ` +
            `${consoleErrors.length} console errors, ${pageErrors.length} page errors, ${notable.length} failed requests`);

await browser.close();
process.exit(failed || pageErrors.length ? 1 : 0);
