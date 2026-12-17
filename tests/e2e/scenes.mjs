/**
 * The 3D scene workspace in a real browser.
 *
 * A scene project is the editor every project has, with the 3D view of a 3D
 * Bounding Box project for its canvas: the same tool rail, shortcuts and undo.
 * A scene streams in behind the VisioFirm loader, preview first, drawn in its
 * file's own coordinates with the camera stood on its floor; the one-click
 * tool boxes the object clicked, not the room; the top, side and front views
 * turn the camera when clicked, and their oriented-box handles resize and
 * turn the box, each drag one undo step and one save; a drag in the view,
 * even from a box, only ever moves the camera; the rail and the keys undo,
 * duplicate, delete, nudge and turn; the box tool's "Add a shape" carries a
 * box to click down, and a second box can be made inside a first;
 * "Fit to points" tightens a box; moving between scenes lets go of the last
 * one's GPU buffers; a scan tilted in its file is seen level and still boxes
 * cleanly, its box stored and exported in the file's coordinates; a scene
 * imported through the dialog opens.
 *
 * Expects `tests/e2e/serve.py` running with a `Room3D` project: two synthetic
 * rooms, each with a 0.6 x 0.4 x 0.5 m crate at (1.0, 0.5) on the floor;
 * room0.ply is +z up, room1.ply as a depth camera tilted 25 degrees saw it.
 * VF_SHOTS names a folder for screenshots of each stage.
 */

import { inflateRawSync } from 'node:zlib';
import { chromium } from 'playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const PROJECT = process.env.VF_SCENE_PROJECT ?? 'Room3D';
const SHOTS = process.env.VF_SHOTS;

let passed = 0;
let failed = 0;
const consoleErrors = [];
const pageErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(60)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'] });
// 340 px wider than the scene needs, for the image details panel beside it:
// the points below were picked on a scene 1,268 px wide.
const page = await (await browser.newContext({ viewport: { width: 1840, height: 950 } })).newPage();
page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(`${m.text()} ${m.location().url}`); });
page.on('pageerror', (e) => pageErrors.push(
    `${e.message}\n      ${(e.stack ?? '').split('\n').slice(1, 4).join('\n      ')}`));
page.on('dialog', (d) => d.accept());
const drafts = [];
page.on('request', (r) => {
    if (r.method() === 'PUT' && /\/annotations$/.test(r.url())) drafts.push(Boolean(JSON.parse(r.postData() || '{}').draft));
});
const snap = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

const sceneProject = await page.evaluate(async (p) => (await fetch(`/api/v1/projects/${p}`)).status, PROJECT);
if (sceneProject !== 200) {
    console.log(`  SKIP  no ${PROJECT} project: the scenes extra is not installed on the server`);
    await browser.close();
    process.exit(0);
}

const api = (path, init) => page.evaluate(async ([p, i]) => {
    const r = await fetch(`/api/v1${p}`, i);
    return r.json();
}, [path, init]);
const sceneInfo = (name) => api(`/projects/${PROJECT}/scenes/${name}`);
for (let i = 0; i < 120; i++) {
    const [a, b] = [await sceneInfo('room0.ply'), await sceneInfo('room1.ply')];
    if (a.ready && b.ready) break;
    await page.waitForTimeout(500);
}

await page.goto(`${BASE}/annotation/${PROJECT}`, { waitUntil: 'networkidle' });

// ------------------------------------------------------------ the editor
const RAIL = ['box3d-mode', 'magic-mode', 'select-mode', 'undo-btn', 'delete-btn', 'duplicate-btn', 'grid-btn',
              'reset-view', 'zoom-in-btn', 'zoom-out-btn', 'save-btn', 'prev-image-btn', 'next-image-btn'];
const rail = await page.evaluate((ids) => ids.filter((id) => !document.getElementById(id)), RAIL);
step('the tool rail of a 3D Bounding Box project is all there', rail.length === 0,
    rail.length ? `missing ${rail.join(', ')}` : `${RAIL.length} buttons`);
step('the one-click tool is the one in hand', await page.locator('#magic-mode.active').count() === 1);
step('there is no image/depth switch', await page.locator('.view-switch-btn').count() === 0);

// Every text and width the loader shows, from before the scene is opened.
await page.evaluate(() => {
    window.loaderLog = [];
    new MutationObserver(() => {
        const root = document.getElementById('scene-loader');
        window.loaderLog.push({
            hidden: root.hidden,
            text: root.querySelector('.scene-loader__text').textContent,
            width: root.querySelector('.scene-loader__bar span').style.width,
        });
    }).observe(document.getElementById('scene-loader'), { attributes: true, subtree: true, childList: true, characterData: true });
});
await page.locator('#image-grid .vb-cell').first().click();
await page.waitForFunction(() => document.getElementById('view3d-stage').dataset.geometries, null, { timeout: 60000 });
const log = await page.evaluate(() => window.loaderLog);
const shown = log.filter((entry) => !entry.hidden);
step('the VisioFirm loader shows in the view', await page.locator('#scene-loader .vf-loader').count() === 1
    && shown.length > 0, `${shown.length} updates`);
step('with the bytes counted as they arrive', shown.some((entry) => / [KMG]?B of /.test(entry.text)),
    shown.map((entry) => entry.text).filter((t) => / of /.test(t)).slice(-1)[0] ?? '');
step('the preview is drawn before the rest has arrived', shown.some((entry) => /Full detail/.test(entry.text)));
step('and the loader is gone once all of it is in', await page.locator('#scene-loader').isHidden());

const canvas = await page.locator('#view3d-stage > canvas').boundingBox();
const shot = async () => (await page.screenshot({ clip: canvas })).toString('base64');
const pixels = (b64s) => page.evaluate(async (all) => Promise.all(all.map(async (data) => {
    const img = new Image();
    img.src = `data:image/png;base64,${data}`;
    await img.decode();
    const c = new OffscreenCanvas(img.width, img.height);
    const g = c.getContext('2d');
    g.drawImage(img, 0, 0);
    return Array.from(g.getImageData(0, 0, img.width, img.height).data);
})), b64s);
const lit = async (b64) => {
    const [px] = await pixels([b64]);
    let bright = 0;
    for (let i = 0; i < px.length; i += 4) if (px[i] + px[i + 1] + px[i + 2] > 300) bright++;
    return bright / (px.length / 4);
};
// The share of pixels that differ between two shots: a camera move is a large share.
const changed = async (a, b) => {
    const [x, y] = await pixels([a, b]);
    let differ = 0;
    for (let i = 0; i < x.length; i += 4) {
        if (Math.abs(x[i] - y[i]) + Math.abs(x[i + 1] - y[i + 1]) + Math.abs(x[i + 2] - y[i + 2]) > 30) differ++;
    }
    return differ / (x.length / 4);
};
const settle = () => page.waitForTimeout(900);
const points = await lit(await shot());
step('the points are drawn', points > 0.02, `${(points * 100).toFixed(1)}% of the view lit`);
await snap('1-scene');
const cameraUp = () => page.evaluate(() => JSON.parse(document.getElementById('view3d-stage').dataset.up));
const degreesApart = (a, b) => Math.acos(Math.min(1, a.reduce((sum, v, i) => sum + v * b[i], 0)
    / Math.hypot(...a) / Math.hypot(...b))) * 180 / Math.PI;
const up0 = await cameraUp();
step('a +z-up scan is seen with +z up', degreesApart(up0, [0, 0, 1]) < 1, JSON.stringify(up0));

/**
 * Where a point of a scene's file is on screen, with the camera the viewer
 * frames that scene with: the points where the file has them, the camera
 * stood on the levelled frame's up (-y), in front of the scene and above it.
 */
const onScreen = (name, filePoint) => page.evaluate(async ([project, scene, point, rect]) => {
    const three = await import('/static/js/jslib/three/three.module.js');
    const info = await (await fetch(`/api/v1/projects/${project}/scenes/${scene}`)).json();
    const [low, high, r] = [info.bounds_min, info.bounds_max, info.rotation];
    const at = new three.Vector3(...point);
    const up = new three.Vector3(-r[3], -r[4], -r[5]);
    const forward = new three.Vector3(r[6], r[7], r[8]);
    const centre = new three.Vector3((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2);
    const size = Math.hypot(high[0] - low[0], high[1] - low[1], high[2] - low[2]);
    const camera = new three.PerspectiveCamera(60, rect.width / rect.height, size / 2000, size * 20);
    camera.up.copy(up);
    camera.position.copy(centre).addScaledVector(up, size * 0.45).addScaledVector(forward, -size * 0.75);
    camera.lookAt(centre);
    camera.updateMatrixWorld();
    const s = at.clone().project(camera);
    return { x: rect.x + (s.x + 1) / 2 * rect.width, y: rect.y + (1 - s.y) / 2 * rect.height };
}, [PROJECT, name, filePoint, canvas]);

const field = (id) => page.evaluate((i) => Number(document.getElementById(i).value), id);
// The box's centre, in the file's coordinates, and how far apart two are.
const centreOf = async () => [await field('box3d-cx'), await field('box3d-cy'), await field('box3d-cz')];
const distance = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));
// Two angles in degrees, as the panel shows them in (-180, 180]: -180 and 180 are the same turn.
const apartDegrees = (a, b) => ((a - b + 540) % 360) - 180;
const size = async () => [await field('box3d-length'), await field('box3d-width'), await field('box3d-height')];
const isCrate = (s) => Math.abs(s[0] - 0.6) < 0.05 && Math.abs(s[1] - 0.4) < 0.05 && Math.abs(s[2] - 0.5) < 0.05;
// The editor's own list: the page's modules, imported again, are the same instances.
const boxCount = () => page.evaluate(async () => (await import('/static/js/globals.js')).annotations.length);
const stored = async (name) => (await api(`/projects/${PROJECT}/images/${name}/annotations`)).annotations;

// ------------------------------------------------------------ one click
await page.locator('#class-tags-container .class-tag-label').first().click();
const crate0 = await onScreen('room0.ply', [1.0, 0.5, 0.5]);
let clicked = page.waitForResponse((r) => /click-box$/.test(r.url()), { timeout: 30000 });
await page.mouse.click(crate0.x, crate0.y);
let response = await clicked;
await page.waitForTimeout(400);
const fitted = await size();
step('one click boxes the crate, not the room', response.status() === 200 && isCrate(fitted),
    `${fitted.map((v) => v.toFixed(3)).join(' x ')} m`);
step('the new box is selected, in its class', (await page.locator('#view3d-label').innerText()) === 'crate');
step('the top, side and front views open on it', await page.locator('.box-view:not([hidden])').count() === 3);
await snap('2-one-click');

// ------------------------------------------------------------ the camera
const boxBefore = JSON.stringify(await size()) + await field('box3d-cx');
const storedBoxes = () => page.evaluate(async () => JSON.stringify(
    (await import('/static/js/globals.js')).annotations.map((a) => a.box3d)));
const boxesBefore = await storedBoxes();
await settle();
const atRest = await shot();
// The mouse is the camera's, even when the drag starts on the box.
const dragFromCrate = async (button) => {
    await page.mouse.move(crate0.x, crate0.y);
    await page.mouse.down({ button });
    await page.mouse.move(canvas.x + canvas.width * 0.85, canvas.y + canvas.height * 0.5, { steps: 8 });
    await page.mouse.up({ button });
    await settle();
};
await dragFromCrate('left');
const orbited = await shot();
step('a drag that starts on the box orbits the camera', await changed(atRest, orbited) > 0.05);
step('and leaves the box alone', boxesBefore === await storedBoxes() && await boxCount() === 1);
await dragFromCrate('right');
step('a right-drag on it pans the camera', await changed(orbited, await shot()) > 0.05);
step('and does not move it either', boxesBefore === await storedBoxes());
const menus = await page.evaluate(() => ['#view3d-stage > canvas', '#box-view-top'].map((selector) =>
    document.querySelector(selector).dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))));
step('right-click shows no menu over the scene or its box views', menus.every((shown) => !shown), JSON.stringify(menus));
await page.keyboard.press('Space');
await settle();
step('Space puts the camera back', await changed(atRest, await shot()) < 0.05);
await page.click('#zoom-in-btn');
await page.click('#zoom-in-btn');
await settle();
step('the zoom buttons move the camera', await changed(atRest, await shot()) > 0.05);
await page.click('#reset-view');
await settle();

// Clicking the top view turns the main camera to look down on the box.
const top = await page.locator('#box-view-top').boundingBox();
const beforeLook = await shot();
await page.mouse.click(top.x + top.width / 2, top.y + 10);
await settle();
const looked = await shot();
step('clicking the top view looks down on the box', await changed(beforeLook, looked) > 0.05);
step('without changing it', boxBefore === JSON.stringify(await size()) + await field('box3d-cx'));
await snap('3-top-view');
await page.click('#reset-view');
await settle();

// ------------------------------------------------------------ fitting in the views
// The top view shows the box's width across and its length up the panel, and
// its face has an oriented box's handles: the right edge's halfway along it,
// the rotation handle 20 pixels above the top edge.
const [widthBefore, lengthBefore, heightBefore] = [await field('box3d-width'), await field('box3d-length'), await field('box3d-height')];
const centreBefore = await centreOf();
const face = await page.evaluate(([w, len, rect]) => {
    const metresPerPixel = Math.max(w / rect.width, len / rect.height) * 1.6;
    return {
        right: rect.x + rect.width / 2 + w / 2 / metresPerPixel,
        middle: rect.y + rect.height / 2,
        rotation: rect.y + rect.height / 2 - len / 2 / metresPerPixel - 20,
    };
}, [widthBefore, lengthBefore, top]);
const handles = await page.evaluate(() => document.querySelectorAll('#box-view-top canvas.box-view-handles').length);
// The oriented box's own colours: red dots on the corners and edges, the blue rotate button.
const [topPixels] = await pixels([(await page.screenshot({ clip: top })).toString('base64')]);
let [red, blue] = [0, 0];
for (let i = 0; i < topPixels.length; i += 4) {
    const [r, g, b] = [topPixels[i], topPixels[i + 1], topPixels[i + 2]];
    if (r > 220 && g < 40 && b < 40) red++;
    if (b > 220 && r < 40 && g < 40) blue++;
}
step('the top view draws the oriented-box handles: red dots, the blue rotate button', handles === 1
    && red > 100 && blue > 40, `${red} red, ${blue} blue pixels`);
await page.mouse.move(face.right, face.middle);
step('the right edge handle shows a resize pointer',
    await page.evaluate(() => document.getElementById('box-view-top').style.cursor) === 'ew-resize');
let saves = drafts.length;
await page.mouse.down();
await page.mouse.move(face.right + 30, face.middle, { steps: 6 });
await page.mouse.up();
await page.waitForTimeout(400);
const widthAfter = await field('box3d-width');
step('dragging the right edge in the top view widens the box', widthAfter > widthBefore + 0.05,
    `${widthBefore.toFixed(3)} -> ${widthAfter.toFixed(3)} m`);
step('and changes nothing else about its size',
    Math.abs((await field('box3d-length')) - lengthBefore) < 1e-6 && Math.abs((await field('box3d-height')) - heightBefore) < 1e-6);
step('its other side stays put: the centre moves half as far',
    Math.abs(distance(await centreOf(), centreBefore) - (widthAfter - widthBefore) / 2) < 0.01);
step('the drag is saved once, when let go', drafts.length === saves + 1, `${drafts.length - saves} saves`);
await page.keyboard.press('Control+z');
step('Ctrl+Z undoes it', Math.abs((await field('box3d-width')) - widthBefore) < 1e-6);

const yawBefore = await field('box3d-yaw');
await page.mouse.move(top.x + top.width / 2, face.rotation);
step('the rotation handle shows a grab pointer',
    await page.evaluate(() => document.getElementById('box-view-top').style.cursor) === 'grab');
saves = drafts.length;
await page.mouse.down();
await page.mouse.move(top.x + top.width / 2 + 50, face.middle - 25, { steps: 8 });
const yawMidway = await field('box3d-yaw');
await page.mouse.up();
await page.waitForTimeout(400);
const yawAfter = await field('box3d-yaw');
step('dragging the rotation handle in the top view turns its yaw', Math.abs(yawAfter - yawBefore) > 5,
    `${yawBefore} -> ${yawAfter} degrees`);
step('about the vertical only, its size kept', Math.abs(await field('box3d-pitch')) < 0.5
    && Math.abs(await field('box3d-roll')) < 0.5 && Math.abs((await field('box3d-width')) - widthBefore) < 1e-6);
step('the panel follows the turn while the handle is still held', Math.abs(yawMidway - yawBefore) > 5
    && Math.abs(yawMidway - yawAfter) < 1e-6);
step('and is saved once too', drafts.length === saves + 1, `${drafts.length - saves} saves`);
await snap('3b-turned-in-top-view');
await page.click('#undo-btn');
step('the undo button turns it back', Math.abs((await field('box3d-yaw')) - yawBefore) < 1e-6);

// The side view looks along the box's width, so its rotate button tips it: pitch, not yaw.
const side = await page.locator('#box-view-side').boundingBox();
const sideRotation = await page.evaluate(([len, h, rect]) => {
    const metresPerPixel = Math.max(len / rect.width, h / rect.height) * 1.6;
    return rect.y + rect.height / 2 - h / 2 / metresPerPixel - 20;
}, [lengthBefore, heightBefore, side]);
const [pitchBefore, rollBefore] = [await field('box3d-pitch'), await field('box3d-roll')];
saves = drafts.length;
await page.mouse.move(side.x + side.width / 2, sideRotation);
await page.mouse.down();
await page.mouse.move(side.x + side.width / 2 + 40, side.y + side.height / 2 - 30, { steps: 8 });
await page.mouse.up();
await page.waitForTimeout(400);
const tipped = Math.abs((await field('box3d-pitch')) - pitchBefore) + Math.abs((await field('box3d-roll')) - rollBefore);
step('the side view\'s rotate button tips the box, leaving its yaw', tipped > 5
    && Math.abs(apartDegrees(await field('box3d-yaw'), yawBefore)) < 0.5, `${tipped.toFixed(1)} degrees of pitch and roll`);
step('saved once as well', drafts.length === saves + 1, `${drafts.length - saves} saves`);
await snap('3c-tipped-in-side-view');
await page.keyboard.press('Control+z');
step('and Ctrl+Z stands it up again', Math.abs((await field('box3d-pitch')) - pitchBefore) < 1e-6
    && Math.abs((await field('box3d-roll')) - rollBefore) < 1e-6);

// ------------------------------------------------------------ keys
await page.mouse.move(canvas.x + 5, canvas.y + 5);
const before = await centreOf();
await page.keyboard.press('Control+ArrowUp');
const after = await centreOf();
step('Ctrl+arrow nudges the box', distance(after, before) > 0.005);
await page.keyboard.press('Control+Shift+ArrowUp');
const raised = (await centreOf()).reduce((sum, v, i) => sum + (v - after[i]) * up0[i], 0);
step('Ctrl+Shift+Up raises it, along the scene\'s up', raised > 0.005, `${(raised * 1000).toFixed(1)} mm`);
const yawKey = await field('box3d-yaw');
await page.keyboard.press('x');
// Shown in (-180, 180]: a turn across 180 reads as -179.
const turned = ((await field('box3d-yaw')) - yawKey + 540) % 360 - 180;
step('X turns it by a degree', Math.abs(turned - 1) < 0.05, `${turned.toFixed(2)} degrees`);
for (let i = 0; i < 3; i++) await page.keyboard.press('Control+z');
step('and Ctrl+Z takes all three back', distance(await centreOf(), before) < 1e-6
    && Math.abs((await field('box3d-yaw')) - yawKey) < 1e-6);

const gridBefore = await page.locator('#grid-btn.active').count();
await page.keyboard.press('g');
step('G toggles the floor grid', await page.locator('#grid-btn.active').count() !== gridBefore);
await page.keyboard.press('g');

// Duplicate, by the rail and by Ctrl+D; delete by the key.
const count = await boxCount();
await page.click('#duplicate-btn');
await page.waitForTimeout(200);
const apart = distance(await centreOf(), before);
step('the duplicate button copies the box beside it', (await boxCount()) === count + 1 && apart > 0.3,
    `${count} -> ${await boxCount()} boxes, ${apart.toFixed(2)} m apart`);
await page.keyboard.press('Control+d');
await page.waitForTimeout(200);
step('Ctrl+D copies it again', (await boxCount()) === count + 2);
await page.keyboard.press('Delete');
await page.waitForTimeout(200);
step('Delete removes the selected box', (await boxCount()) === count + 1);
await page.click('#delete-btn');
await page.waitForTimeout(200);
step('nothing selected, the delete button removes nothing', (await boxCount()) === count + 1);
await page.click('#undo-btn');
await page.click('#undo-btn');
await page.waitForTimeout(200);
step('undo brings back what was deleted and duplicated, in turn', (await boxCount()) === count + 1);
await page.keyboard.press('Control+z');
await page.waitForTimeout(200);
step('back to the one box', (await boxCount()) === count);

// The 3D box tool opens its flyout to its left; "Add a shape" carries a box
// under the pointer, standing on what is under it, until a click puts it down.
await page.click('#box3d-mode');
const tool = await page.locator('#box3d-mode').boundingBox();
const flyout = await page.locator('#box3d-flyout .vf-popover__panel').boundingBox();
step('the 3D box tool opens a flyout to its left', flyout !== null && flyout.x + flyout.width <= tool.x + 1
    && Math.abs(flyout.y - tool.y) < tool.height, flyout ? `${flyout.x + flyout.width} vs ${tool.x}` : 'not shown');
await page.click('#box3d-add');
step('"Add a shape" closes it and carries a box', await page.locator('#box3d-flyout .vf-popover__panel').isHidden()
    && await page.locator('#view3d-stage.is-adding').count() === 1);
const floor = await onScreen('room0.ply', [-1.5, 1.5, 0.0]);
await page.mouse.move(floor.x - 30, floor.y);
await page.mouse.move(floor.x, floor.y, { steps: 4 });
await page.waitForTimeout(300);
await snap('5-add-a-shape');
const savesBeforeAdding = drafts.length;
await page.mouse.click(floor.x, floor.y);
await page.waitForTimeout(400);
const added = await centreOf();
const [addedLength, addedWidth, addedHeight] = await size();
// Its bottom on the floor, under where it was clicked: its middle half its height above.
const onFloor = [-1.5 + up0[0] * addedHeight / 2, 1.5 + up0[1] * addedHeight / 2, up0[2] * addedHeight / 2];
step('a click puts it down there as a new, selected box', (await boxCount()) === count + 1
    && distance(added, onFloor) < 0.1 && (await page.locator('#view3d-label').innerText()) === 'crate',
    `${added.map((v) => v.toFixed(2)).join(', ')}, ${distance(added, onFloor).toFixed(3)} m off`);
step('the size of the class\'s last box', isCrate([addedLength, addedWidth, addedHeight]),
    `${[addedLength, addedWidth, addedHeight].map((v) => v.toFixed(2)).join(' x ')} m`);
step('saved once', drafts.length === savesBeforeAdding + 1, `${drafts.length - savesBeforeAdding} saves`);
step('and the pointer stops carrying one', await page.locator('#view3d-stage.is-adding').count() === 0);
await page.click('#box3d-mode');
await page.click('#box3d-add');
await page.keyboard.press('Escape');
await page.mouse.click(floor.x + 40, floor.y);
await page.waitForTimeout(300);
step('Escape drops a carried box: the next click adds nothing', (await boxCount()) === count + 1
    && await page.locator('#view3d-stage.is-adding').count() === 0);
// Selecting, with two boxes in the scene: the crate's, and the one just
// added on the floor. A click picks the box whose faces it lands on.
const label = () => page.locator('#view3d-label').innerText();
const selectedNear = async (point) => (await label()) === 'crate' && distance(await centreOf(), point) < 0.05;
const empty = await onScreen('room0.ply', [1.8, -2.2, 0.0]);
const clickAt = async (at, button = 'left') => {
    await page.mouse.click(at.x, at.y, { button });
    await page.waitForTimeout(300);
};
await clickAt(crate0);
const crateCentre0 = await centreOf();
step('with the 3D box tool, a click on a box selects it', (await boxCount()) === count + 1
    && isCrate(await size()) && distance(crateCentre0, added) > 0.5);
await clickAt(floor);
step('and a click on the second box selects that one', await selectedNear(added));
await clickAt(empty);
step('a click on empty space selects nothing', (await label()) === 'none selected');
await clickAt(floor, 'right');
step('a right click on the second box selects it too', await selectedNear(added));
await page.click('#select-mode');
await clickAt(crate0);
step('the select tool selects the first box with a click', await selectedNear(crateCentre0));
await clickAt(floor, 'right');
step('and the second with a right click', await selectedNear(added));
await clickAt(empty);
step('and clears the selection on empty space', (await label()) === 'none selected');
await clickAt(floor);
const bothBefore = await storedBoxes();
await page.mouse.move(floor.x, floor.y);
await page.mouse.down();
await page.mouse.move(floor.x + 120, floor.y - 60, { steps: 8 });
await page.mouse.up();
await settle();
step('a drag over the selected box still only moves the camera', bothBefore === await storedBoxes()
    && await selectedNear(added));
await page.keyboard.press('Space');
await settle();
await page.keyboard.press('Delete');
await page.waitForTimeout(200);

// A second box where one already stands: the one-click tool boxes the crate
// again inside its box, rather than selecting that box.
await page.click('#magic-mode');
clicked = page.waitForResponse((r) => /click-box$/.test(r.url()), { timeout: 30000 });
await page.mouse.click(crate0.x, crate0.y);
await clicked;
await page.waitForTimeout(300);
// The camera was put back with Space after a drag: the click lands where it was
// aimed, on the crate's top, not wherever the drag's momentum carried the view.
step('two boxes can be made on one object of a scene', (await boxCount()) === count + 1 && isCrate(await size()),
    (await size()).map((v) => v.toFixed(3)).join(' x '));

// Fit to points: the crate's second box grown and turned is tightened back onto it.
await page.fill('#box3d-width', '0.7');
await page.locator('#box3d-width').dispatchEvent('change');
await page.click('#box3d-fit');
await page.waitForTimeout(800);
const refit = await size();
step('Fit to points tightens it back onto the crate', isCrate(refit),
    `${refit.map((v) => v.toFixed(3)).join(' x ')} m`);
await page.keyboard.press('Delete');
await page.waitForTimeout(200);

// ------------------------------------------------------------ switching scenes
const geometries = () => page.evaluate(() => Number(document.getElementById('view3d-stage').dataset.geometries));
const waitLoaded = async (name) => {
    await page.waitForFunction((n) => document.getElementById('view3d-stage').dataset.scene === n, name,
                               { timeout: 60000 });
};
await page.mouse.move(canvas.x + 5, canvas.y + 5);
await page.keyboard.press('ArrowRight');
await waitLoaded('room1.ply');
step('the right arrow opened the next scene',
    await page.evaluate(() => document.getElementById('view3d-stage').dataset.scene) === 'room1.ply');
step('the boxes were saved as a draft on leaving the scene', drafts.length > 0 && drafts.every(Boolean),
    `${drafts.length} saves`);
const saved0 = await stored('room0.ply');
step('the box is stored with the scene', saved0.length === 1 && isCrate([saved0[0].box3d.length, saved0[0].box3d.width, saved0[0].box3d.height]),
    JSON.stringify(saved0[0]?.box3d ?? null));

// A scan saved by a tilted depth camera: seen level on its floor, and one click still boxes the crate.
step('a tilted camera scan is levelled on its floor',
    (await page.locator('#scene-info').innerText()).includes('levelled'), await page.locator('#scene-info').innerText());
const pitch = 25 * Math.PI / 180;
// The floor's normal in that file: the room's +z, as the tipped camera recorded it.
const floorNormal = [0, -Math.cos(pitch), -Math.sin(pitch)];
const up1 = await cameraUp();
step('the camera stands on the floor\'s normal', degreesApart(up1, floorNormal) < 3,
    `${degreesApart(up1, floorNormal).toFixed(2)} degrees off`);
const camera = ([x, y, z]) => {
    const [cx, cy, cz] = [-y, -z, x];
    return [cx, Math.cos(pitch) * cy - Math.sin(pitch) * cz, Math.sin(pitch) * cy + Math.cos(pitch) * cz];
};
const crate1 = await onScreen('room1.ply', camera([1.0, 0.5, 0.5]));
clicked = page.waitForResponse((r) => /click-box$/.test(r.url()), { timeout: 30000 });
await page.mouse.click(crate1.x, crate1.y);
response = await clicked;
await page.waitForTimeout(400);
const tilted = await size();
step('and one click there boxes the crate, upright', response.status() === 200 && isCrate(tilted)
    && Math.abs(await field('box3d-pitch')) < 0.5 && Math.abs(await field('box3d-roll')) < 0.5,
    `${tilted.map((v) => v.toFixed(3)).join(' x ')} m`);
const crateCentre = camera([1.0, 0.5, 0.25]);
const centre1 = [await field('box3d-cx'), await field('box3d-cy'), await field('box3d-cz')];
step('its centre is in the file\'s own coordinates', Math.hypot(...centre1.map((v, i) => v - crateCentre[i])) < 0.03,
    `${centre1.map((v) => v.toFixed(3)).join(', ')}`);
await snap('4-tilted-scan');

// What the GPU holds with both scenes' boxes in place, then after going back and forth.
await page.click('#prev-image-btn');
await waitLoaded('room0.ply');
await page.click('#next-image-btn');
await waitLoaded('room1.ply');
const second = await geometries();
const counts = [];
for (let i = 0; i < 3; i++) {
    await page.click('#prev-image-btn');
    await waitLoaded('room0.ply');
    await page.click('#next-image-btn');
    await waitLoaded('room1.ply');
    counts.push(await geometries());
}
step('switching scenes does not grow GPU memory', counts.every((c) => c === second),
    `${second} geometries, then ${counts.join(', ')}`);

// ------------------------------------------------------------ import and export
await page.click('#viewport-btn-annotation');
await page.click('#import-images-btn');
const header = 'ply\nformat ascii 1.0\nelement vertex 4000\nproperty float x\nproperty float y\nproperty float z\nend_header\n';
const rows = Array.from({ length: 4000 }, (_, i) => `${(i % 40) / 10} ${Math.floor(i / 40) / 10} ${(i % 7) / 50}`);
await page.setInputFiles('#import-images-zone [data-files]',
    [{ name: 'hand.ply', mimeType: 'application/octet-stream', buffer: Buffer.from(header + rows.join('\n') + '\n') }]);
await page.waitForFunction(() => !document.querySelector('#import-images-form button[type="submit"]').disabled, null, { timeout: 60000 });
await page.click('#import-images-form button[type="submit"]');
const imported = page.locator('#image-grid .vb-cell[data-tip="hand.ply"]');
await imported.waitFor({ timeout: 60000 });
await imported.click();
await waitLoaded('hand.ply');
step('an imported PLY is converted and opens', (await page.locator('#scene-info').innerText()).startsWith('4,000 points'),
    await page.locator('#scene-info').innerText());
await page.click('#viewport-btn-annotation');
step('and the grid shows it once it is drawn', await imported.locator('.vb-thumb').evaluate(async (img) => {
    for (let left = 60; left > 0 && !(img.complete && img.naturalWidth > 1); left -= 1) await new Promise((done) => setTimeout(done, 500));
    return img.naturalWidth > 1 && !img.parentElement.classList.contains('is-converting');
}));

/** One file out of a ZIP: walk its local headers, which carry the sizes when the archive is not streamed. */
const unzip = (zip, wanted) => {
    for (let at = 0; zip.readUInt32LE(at) === 0x04034b50;) {
        const method = zip.readUInt16LE(at + 8), size = zip.readUInt32LE(at + 18);
        const nameLength = zip.readUInt16LE(at + 26), extra = zip.readUInt16LE(at + 28);
        const name = zip.toString('utf8', at + 30, at + 30 + nameLength);
        const body = zip.subarray(at + 30 + nameLength + extra, at + 30 + nameLength + extra + size);
        if (name === wanted) return (method === 8 ? inflateRawSync(body) : body).toString('utf8');
        at += 30 + nameLength + extra + size;
    }
    return null;
};
const archive = await page.request.post(`${BASE}/api/v1/projects/${PROJECT}/exports`, {
    data: { format: 'KITTI_3D', split_choices: ['train'], split_ratios: { train: 100 } },
});
const zip = await archive.body();
const frames = JSON.parse(unzip(zip, 'scenes.json') ?? '{}');
step('KITTI export carries the labels and the scene frames', archive.status() === 200
    && unzip(zip, 'train/label_2/room0.txt') !== null && 'room1.ply' in frames, `${archive.status()}`);
const kept = await stored('room1.ply');
step('and each box exactly as stored, in the file\'s coordinates', kept.length === 1
    && JSON.stringify(frames['room1.ply'].boxes.map(({ label, ...box }) => box)) === JSON.stringify(kept.map((a) => a.box3d))
    && Math.hypot(kept[0].box3d.cx - crateCentre[0], kept[0].box3d.cy - crateCentre[1], kept[0].box3d.cz - crateCentre[2]) < 0.03,
    JSON.stringify(frames['room1.ply']?.boxes ?? null));

console.log(`\n--- console errors ---\n  ${consoleErrors.length ? consoleErrors.join('\n  ') : 'none'}`);
console.log(`--- uncaught page errors ---\n  ${pageErrors.length ? pageErrors.join('\n  ') : 'none'}`);
console.log(`\nRESULT: ${passed}/${passed + failed} steps passed, ${consoleErrors.length} console errors, ${pageErrors.length} page errors`);
await browser.close();
process.exit(failed || consoleErrors.length || pageErrors.length ? 1 : 0);
