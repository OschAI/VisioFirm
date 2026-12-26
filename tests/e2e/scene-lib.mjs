/**
 * What the suites of the 3D scene workspace share: a page with the `Room3D`
 * project of serve.py, its scenes ready and without boxes, and looking at what
 * the view shows.
 *
 * The project has two synthetic rooms, each with a 0.6 x 0.4 x 0.5 m crate at
 * (1.0, 0.5) on the floor; room0.ply is +z up, room1.ply as a depth camera
 * tilted 25 degrees saw it. VF_SHOTS names a folder for screenshots of each stage.
 */
import { BASE, call, chipSays, login } from './keyboard-lib.mjs';
import { atRest, changed, countDraws, pictureOf } from './pixels.mjs';
import { eventually, visit } from './waits.mjs';

export const PROJECT = process.env.VF_SCENE_PROJECT ?? 'Room3D';
const SHOTS = process.env.VF_SHOTS;

export const page = await login('pwuser');
// 340 px wider than the scene needs, for the image details panel beside it:
// the points below were picked on a scene 1,268 px wide.
await page.setViewportSize({ width: 1840, height: 950 });
export const drafts = [];
page.on('request', (r) => {
    if (r.method() === 'PUT' && /\/annotations$/.test(r.url())) drafts.push(Boolean(JSON.parse(r.postData() || '{}').draft));
});
export const snap = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

const isReady = async (name) => (await call(page, 'GET', `/projects/${PROJECT}/scenes/${name}`)).ready === true;
await countDraws(page);
/** After a drag that takes long, as the camera glides to a stop: see `movedFrom`. */
export const settle = () => atRest(page);

/** Where the scene is drawn, once one is open. */
export let canvas;
export const shot = () => pictureOf(page, canvas);
export const cameraUp = () => page.evaluate(() => JSON.parse(document.getElementById('view3d-stage').dataset.up));
export const degreesApart = (a, b) => Math.acos(Math.min(1, a.reduce((sum, v, i) => sum + v * b[i], 0)
    / Math.hypot(...a) / Math.hypot(...b))) * 180 / Math.PI;

/**
 * Where a point of a scene's file is on screen, with the camera the viewer
 * frames that scene with: the points where the file has them, the camera
 * stood on the levelled frame's up (-y), in front of the scene and above it.
 */
export const onScreen = (name, filePoint) => page.evaluate(async ([project, scene, point, rect]) => {
    const three = await import('/dev/js/three.module.js');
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

/** The view and its panel follow an undo on the next frame. */
export const drawn = () => page.evaluate(() => new Promise((done) => { requestAnimationFrame(() => requestAnimationFrame(done)); }));
export const field = (id) => page.evaluate((i) => Number(document.getElementById(i).value), id);
// The box's centre, in the file's coordinates, and how far apart two are.
export const centreOf = async () => [await field('box3d-cx'), await field('box3d-cy'), await field('box3d-cz')];
export const distance = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]));
// Two angles in degrees, as the panel shows them in (-180, 180]: -180 and 180 are the same turn.
export const apartDegrees = (a, b) => ((a - b + 540) % 360) - 180;
export const size = async () => [await field('box3d-length'), await field('box3d-width'), await field('box3d-height')];
export const isCrate = (s) => Math.abs(s[0] - 0.6) < 0.05 && Math.abs(s[1] - 0.4) < 0.05 && Math.abs(s[2] - 0.5) < 0.05;
// The editor's own list: the page's modules, imported again, are the same instances.
export const boxCount = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.length);
export const stored = async (name) => (await call(page, 'GET', `/projects/${PROJECT}/images/${name}/annotations`)).annotations;

export const storedBoxes = () => page.evaluate(async () => JSON.stringify(
    (await import('/dev/js/editor.js')).editor.annotations.map((a) => a.box3d)));

/** Open the project, its scenes ready and without the boxes of a session before. */
export async function openProject() {
    for (const name of ['room0.ply', 'room1.ply']) {
        await eventually(() => isReady(name));
        await call(page, 'PUT', `/projects/${PROJECT}/images/${name}/annotations`, { draft: true, annotations: [] });
    }
    await visit(page, `${BASE}/annotation/${PROJECT}`);
}
/** Open the first scene from the grid, until all of its points are in. */
export async function openScene() {
    await page.locator('#image-grid .vb-cell').first().click();
    await page.waitForFunction(() => document.getElementById('view3d-stage').dataset.geometries, null, { timeout: 60000 });
    canvas = await page.locator('#view3d-stage > canvas').boundingBox();
}
export const atCrate = () => onScreen('room0.ply', [1.0, 0.5, 0.5]);
/** Click with the one-click tool until its box, the `count`th of the scene, is there; the answer's status. */
export async function oneClick(at, count) {
    const answer = page.waitForResponse((r) => /click-box$/.test(r.url()), { timeout: 60000 });
    await page.mouse.click(at.x, at.y);
    const status = (await answer).status();
    await eventually(boxCount, (n) => n === count);
    return status;
}
/** The view shows another picture than `picture`; the camera may still be coming to rest. */
export const movedFrom = async (picture) => await eventually(async () => changed(page, picture, await shot()), (part) => part > 0.05) > 0.05;
export const backAt = async (picture) => await eventually(async () => changed(page, picture, await shot()), (part) => part < 0.05) < 0.05;
/** The saves made since there were `before`, once the first has been made and the chip says all is saved. */
export async function savesSince(before) {
    await eventually(() => drafts.length > before);
    await chipSays(page);
    return drafts.length - before;
}

/** The project's first scene open, its crate boxed with one click; where on screen the crate is. */
export async function boxedCrate() {
    await openProject();
    await openScene();
    await page.locator('#class-tags-container .class-tag-label').first().click();
    const crate = await atCrate();
    await oneClick(crate, 1);
    return crate;
}
