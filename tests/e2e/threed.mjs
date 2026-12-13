/**
 * The 3D annotation workspace in a real browser.
 *
 * Exercises what nothing else can: that three.js loads from the vendored copy,
 * that a point cloud decodes and renders, that shift-clicking the cloud places
 * a metric box, and that the box survives a save and a reload.
 *
 * Expects `tests/e2e/serve.py` running with a `Yard3D` project.
 */

import { chromium } from 'playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = process.env.VF_3D_PROJECT ?? 'Yard3D';

let passed = 0;
let failed = 0;
const consoleErrors = [];
const pageErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(52)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'] });
const page = await (await browser.newContext()).newPage();
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
// Every PUT of an image's annotations. Edits are saved when they are
// finished, not on every nudge or view switch, and those automatic saves are
// drafts: only Save/Approve accepts the image's proposals.
let saves = 0;
const drafts = [];
page.on('request', (r) => {
    if (r.method() !== 'PUT' || !/\/annotations$/.test(r.url())) return;
    saves++;
    drafts.push(Boolean(JSON.parse(r.postData() || '{}').draft));
});
page.on('pageerror', (e) => pageErrors.push(
    `${e.message}\n      ${(e.stack ?? '').split('\n').slice(1, 4).join('\n      ')}`));

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });
step('3D project opens', await page.locator('#labeling-canvas').count() === 1);
step('the view switch is present', await page.locator('.view-switch-btn').count() === 3);

await page.locator('#image-grid .vb-cell').first().click();
await page.waitForTimeout(1200);

// ----------------------------------------------------------------- depth
await page.click('.view-switch-btn[data-view="depth"]');
await page.waitForFunction(
    () => !document.querySelector('.view-switch-btn[data-view="depth"]').disabled,
    null, { timeout: 180000 },
);
step('depth view becomes active',
    await page.locator('.view-switch-btn[data-view="depth"]').evaluate(b => b.classList.contains('active')));

const depth = await page.evaluate(async (project) => {
    const { api } = await import('/static/js/api.js');
    const name = (await api.images.page(project, { order: 'id', limit: 1 })).items[0].filename;
    const info = await api.depth.get(project, name);
    return { name, model: info.model, min: info.min_depth, max: info.max_depth,
             url: info.url, camera: info.camera };
}, PROJECT);
step('a depth map was estimated and cached', depth.max > depth.min,
    `${depth.model} ${depth.min.toFixed(2)}..${depth.max.toFixed(2)} m`);
step('the default backend is the metric one', depth.model.startsWith('moge-'), depth.model);
step('MoGe reported the camera it inferred',
    depth.camera !== null && depth.camera.inferred === true
    && depth.camera.hfov_degrees > 10 && depth.camera.hfov_degrees < 170,
    depth.camera ? `fx=${depth.camera.fx.toFixed(0)}px, ${depth.camera.hfov_degrees.toFixed(1)} deg`
                 : 'no camera on the response');

const depthResponse = await page.request.get(`${BASE}${depth.url}`);
step('the depth PNG is served', depthResponse.status() === 200,
    `${depthResponse.headers()['content-type']}, ${(await depthResponse.body()).length} bytes`);

// An outline -- what the one-click (SAM) tool sends -- gets a box fitted to
// the depth inside it. The red block faces the camera square-on, so the box's
// long side runs across the image and spans the block's 180 px.
const fitted = await page.evaluate(async ([project, name]) => {
    const { api } = await import('/static/js/api.js');
    return api.depth.lift(project, name, {
        x: 125, y: 205, width: 170, height: 120,
        polygon: [[125, 205], [295, 205], [295, 325], [125, 325]],
    });
}, [PROJECT, depth.name]);
const spanned = fitted.length * depth.camera.fx / fitted.cz;
step('an outline lifts to a box that spans the object',
    Math.abs(spanned - 170) < 25 && fitted.pitch === 0 && fitted.roll === 0
    && Math.abs(Math.abs(fitted.yaw) - Math.PI / 2) < 0.15,
    `${spanned.toFixed(0)} px across, yaw ${(fitted.yaw * 180 / Math.PI).toFixed(0)} deg, ` +
    `${fitted.cz.toFixed(2)} m out`);

// ------------------------------------------------------------------- 3D
await page.click('.view-switch-btn[data-view="3d"]');
await page.waitForFunction(
    () => !document.querySelector('.view-switch-btn[data-view="3d"]').disabled,
    null, { timeout: 180000 },
);
await page.waitForTimeout(1500);

step('the 3D stage is visible',
    await page.locator('#view3d-stage').isVisible()
    && await page.locator('#view3d-stage canvas').count() === 1);

const cloud = await page.evaluate(async ([project, name]) => {
    const { api } = await import('/static/js/api.js');
    const { decodeCloud } = await import('/static/js/view3d.js');
    const buffer = await api.depth.cloud(project, name, { stride: 2 });
    const data = decodeCloud(buffer);
    let zmin = Infinity, zmax = -Infinity;
    for (let i = 2; i < data.points.length; i += 3) {
        zmin = Math.min(zmin, data.points[i]); zmax = Math.max(zmax, data.points[i]);
    }
    return { count: data.count, fx: data.camera.fx, zmin, zmax, colours: data.colours.length };
}, [PROJECT, depth.name]);
step('the point cloud decodes', cloud.count > 1000 && cloud.colours === cloud.count * 3,
    `${cloud.count} points, fx=${cloud.fx.toFixed(1)}`);
step('cloud depth is metric and in front of the camera', cloud.zmin > 0 && cloud.zmax > cloud.zmin,
    `z ${cloud.zmin.toFixed(2)}..${cloud.zmax.toFixed(2)} m`);

const rendered = await page.evaluate(() => {
    const canvas = document.querySelector('#view3d-stage canvas');
    const gl = canvas.getContext('webgl2') ?? canvas.getContext('webgl');
    return { width: canvas.width, height: canvas.height, hasContext: gl !== null };
});
step('WebGL is rendering the stage', rendered.hasContext && rendered.width > 0,
    `${rendered.width}x${rendered.height}`);

// The cloud must be built with the camera MoGe inferred, not an assumed 60 deg.
step('the cloud uses the inferred camera',
    depth.camera !== null && Math.abs(cloud.fx - depth.camera.fx) < 1,
    `cloud fx=${cloud.fx.toFixed(1)} vs inferred ${depth.camera?.fx.toFixed(1)}`);

const picker = await page.evaluate(() => {
    const select = document.getElementById('depth-model');
    return {
        options: Array.from(select?.options ?? []).map((o) => o.value),
        selected: select?.value,
        camera: document.getElementById('depth-camera')?.textContent ?? '',
    };
});
step('the depth model picker is populated',
    picker.options.includes('moge-2-vits') && picker.options.some((o) => o.startsWith('yolo26')),
    `${picker.options.length} models, ${picker.selected} selected`);
step('the panel says which camera is in use',
    picker.camera.includes('inferred'), picker.camera);

// --------------------------------------------------------- placing a box
await page.locator('#class-tags-container .class-tag-label').first().click();
const stage = await page.locator('#view3d-stage canvas').boundingBox();
await page.keyboard.down('Shift');
await page.mouse.click(stage.x + stage.width * 0.5, stage.y + stage.height * 0.55);
await page.keyboard.up('Shift');
await page.waitForTimeout(400);

const placed = await page.evaluate(() => {
    const value = (id) => Number(document.getElementById(id)?.value);
    return {
        label: document.getElementById('view3d-label')?.textContent,
        length: value('box3d-length'), width: value('box3d-width'),
        height: value('box3d-height'), cz: value('box3d-cz'),
    };
});
step('shift-click places a box and fills the panel',
    Number.isFinite(placed.cz) && placed.cz > 0 && placed.length > 0,
    `${placed.length}x${placed.width}x${placed.height} m at z=${placed.cz}`);

await page.waitForTimeout(400);
const savesAfterPlacing = saves;
step('placing a box saves it once', savesAfterPlacing === 1, `${savesAfterPlacing} saves`);
step('that automatic save is a draft, not an approval', drafts[0] === true, JSON.stringify(drafts));

// Edit it through the panel, which is how a 3D box is adjusted.
await page.fill('#box3d-length', '4.6');
await page.dispatchEvent('#box3d-length', 'change');
// Angles are typed in degrees and stored in radians.
await page.fill('#box3d-yaw', '23');
await page.dispatchEvent('#box3d-yaw', 'change');
// Pitch and roll by their buttons: +15 then +1 pitch, -15 roll.
await page.click('.view3d-rotate [data-rotate="pitch"][data-step="15"]');
await page.click('.view3d-rotate [data-rotate="pitch"][data-step="1"]');
await page.click('.view3d-rotate [data-rotate="roll"][data-step="-15"]');
await page.waitForTimeout(300);
const angles = await page.evaluate(() => ['yaw', 'pitch', 'roll'].map(
    a => Number(document.getElementById(`box3d-${a}`).value)));
step('rotation buttons and fields read in degrees', JSON.stringify(angles) === '[23,16,-15]',
    JSON.stringify(angles));
await page.screenshot({ path: process.env.VF_SHOT ?? '/tmp/vf-3d.png' });
step('nudging the selected box does not save', saves === savesAfterPlacing,
    `${saves - savesAfterPlacing} saves during edits`);

// Image, Depth and 3D are one image shown three ways: switching between
// them, mid-edit, saves nothing and loses nothing.
await page.click('.view-switch-btn[data-view="image"]');
await page.waitForTimeout(1500);
await page.click('.view-switch-btn[data-view="3d"]');
await page.waitForTimeout(2500);
step('switching view does not save', saves === savesAfterPlacing,
    `${saves - savesAfterPlacing} saves on switching`);

await page.click('#save-btn');
await page.waitForTimeout(1500);

const stored = await page.evaluate(async ([project, name]) => {
    const { api } = await import('/static/js/api.js');
    const page_ = await api.images.annotations(project, name);
    return page_.annotations.map(a => ({ type: a.type, label: a.label, box3d: a.box3d }));
}, [PROJECT, depth.name]);
step('the 3D box is persisted', stored.length === 1 && stored[0].type === 'box3d',
    JSON.stringify(stored[0] ?? null));
step('panel edits reached the server',
    Math.abs((stored[0]?.box3d?.length ?? 0) - 4.6) < 1e-6
    && Math.abs((stored[0]?.box3d?.yaw ?? 0) - 23 * Math.PI / 180) < 1e-6
    && Math.abs((stored[0]?.box3d?.pitch ?? 0) - 16 * Math.PI / 180) < 1e-6
    && Math.abs((stored[0]?.box3d?.roll ?? 0) + 15 * Math.PI / 180) < 1e-6);

// ------------------------------------------------------------ the camera
// The right button does nothing; Ctrl-drag orbits, Ctrl+Shift-drag pans.
const view = await page.locator('#view3d-stage canvas').boundingBox();
const shot = async () => (await page.screenshot({ clip: view })).toString('base64');
// The share of pixels that changed between two shots. WebGL frames are not
// bit-identical even at rest, so a camera move is a large share, not any change.
const changed = (a, b) => page.evaluate(async ([pa, pb]) => {
    const pixels = async (b64) => {
        const img = new Image();
        img.src = `data:image/png;base64,${b64}`;
        await img.decode();
        const c = new OffscreenCanvas(img.width, img.height);
        const g = c.getContext('2d');
        g.drawImage(img, 0, 0);
        return g.getImageData(0, 0, img.width, img.height).data;
    };
    const [x, y] = [await pixels(pa), await pixels(pb)];
    let differ = 0;
    for (let i = 0; i < x.length; i += 4) {
        if (Math.abs(x[i] - y[i]) + Math.abs(x[i + 1] - y[i + 1]) + Math.abs(x[i + 2] - y[i + 2]) > 30) differ++;
    }
    return differ / (x.length / 4);
}, [a, b]);
const drag = async (button, modifiers = []) => {
    for (const key of modifiers) await page.keyboard.down(key);
    await page.mouse.move(view.x + view.width * 0.3, view.y + view.height * 0.3);
    await page.mouse.down({ button });
    await page.mouse.move(view.x + view.width * 0.6, view.y + view.height * 0.5, { steps: 8 });
    await page.mouse.up({ button });
    for (const key of [...modifiers].reverse()) await page.keyboard.up(key);
    await page.waitForTimeout(900);  // let the damping settle
};
await page.waitForTimeout(900);
const boxField = () => page.evaluate(() => document.getElementById('box3d-cx')?.value);
const beforeRight = await shot();
const boxBefore = await boxField();
await drag('right');
const afterRight = await shot();
const rightShare = await changed(beforeRight, afterRight);
step('a right-drag leaves the 3D view and the box alone',
    rightShare < 0.01 && boxBefore === await boxField(), `${(rightShare * 100).toFixed(2)}% of pixels changed`);
await drag('left', ['Control']);
const afterOrbit = await shot();
const orbitShare = await changed(afterRight, afterOrbit);
step('Ctrl-drag turns the camera', orbitShare > 0.05, `${(orbitShare * 100).toFixed(1)}% of pixels changed`);
await drag('left', ['Control', 'Shift']);
const panShare = await changed(afterOrbit, await shot());
step('Ctrl+Shift-drag pans the camera', panShare > 0.05, `${(panShare * 100).toFixed(1)}% of pixels changed`);

await page.reload({ waitUntil: 'networkidle' });
await page.locator('#image-grid .vb-cell').first().click();
await page.waitForTimeout(1000);
await page.click('.view-switch-btn[data-view="3d"]');
await page.waitForFunction(
    () => !document.querySelector('.view-switch-btn[data-view="3d"]').disabled,
    null, { timeout: 180000 },
);
await page.waitForTimeout(800);
const reloaded = await page.evaluate(() => document.querySelectorAll('#view3d-stage canvas').length);
step('the 3D view reopens after a reload', reloaded === 1);

console.log(`\n--- console errors ---\n  ${consoleErrors.length ? consoleErrors.join('\n  ') : 'none'}`);
console.log(`--- uncaught page errors ---\n  ${pageErrors.length ? pageErrors.join('\n  ') : 'none'}`);
console.log(`\nRESULT: ${passed}/${passed + failed} steps passed, ${consoleErrors.length} console errors, ${pageErrors.length} page errors`);
await browser.close();
process.exit(failed || pageErrors.length ? 1 : 0);
