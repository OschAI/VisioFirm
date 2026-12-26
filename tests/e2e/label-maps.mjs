/**
 * What a label map keeps of the masks in view: the proposals a person
 * approves are theirs to paint on, and a mask that came without its box is
 * one like any other. What is painted on an approved image waits for Save.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does, with the modules
 * under /dev/js/ that shapes-lib.mjs looks into.
 */
import { BASE, call, chip, chipSays, finish, login, openEditor, press, session, step } from './keyboard-lib.mjs';
import { onPage, openShapes } from './shapes-lib.mjs';
import { eventually, settled } from './waits.mjs';

const page = await login('pwuser');
const [WIDTH, HEIGHT] = [960, 640];

/** A rectangle as COCO's runs, down the columns. */
const mask = (x, y, across, down) => ({ size: [HEIGHT, WIDTH], counts: [x * HEIGHT + y,
    ...Array.from({ length: across - 1 }, () => [down, HEIGHT - down]).flat(), down, (WIDTH - x - across) * HEIGHT + HEIGHT - y - down] });
/** The pixels stored of each class. */
async function areas(name) {
    await chipSays(page);
    const { annotations } = await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`);
    return Object.fromEntries(annotations.map(({ label, mask: { counts } }) => [label, counts.filter((_, i) => i % 2).reduce((sum, run) => sum + run, 0)]));
}
/** The colour at a point of the image. */
const colour = (x, y) => page.evaluate(async ([ix, iy]) => {
    const { canvas, toCanvasCoords } = (await import('/dev/js/editor.js')).editor;
    for (let i = 0; i < 3; i++) await new Promise((next) => { requestAnimationFrame(next); });
    const at = toCanvasCoords(ix, iy);
    return canvas.getContext('2d').getImageData(at.x, at.y, 1, 1).data.join();
}, [x, y]);
async function stroke(label, from, to) {
    await page.locator('.class-tag-label', { hasText: label }).click();
    await page.click('#brush-mode');
    await page.mouse.move(...await onPage(page, ...from));
    await page.mouse.down();
    await page.mouse.move(...await onPage(page, ...to), { steps: 4 });
    await page.mouse.up();
}
/** An image with these proposals, open. */
async function proposed(title, predictions) {
    const name = await openShapes(page, title, 'Semantic Segmentation', []);
    const answer = await call(page, 'PUT', `/projects/${name}/images/shot_1.png/predictions`, { origin: 'model:x', replace: false, predictions });
    if (answer?.detail) throw new Error(JSON.stringify(answer));
    await openEditor(page, name);
    await eventually(() => page.locator('#annotation-summary').innerText(), (text) => text.startsWith(`${predictions.length} of`));
    return name;
}

await session('painted after Approve', async () => {
    const name = await proposed('Approved', [
        { label: 'car', mask: mask(100, 100, 100, 80), bbox: [100, 100, 100, 80], confidence: 0.9 },
        { label: 'van', mask: mask(700, 400, 100, 80), bbox: [700, 400, 100, 80], confidence: 0.8 }]);
    const faint = await colour(750, 440);
    await page.click('#approve-btn');
    const approved = await areas(name);
    step('approved, both are stored', approved.car === 8000 && approved.van === 8000, JSON.stringify(approved));
    step('and shown as a person\'s', await colour(750, 440) !== faint, faint);
    await stroke('car', [190, 140], [260, 140]);
    await settled(page);
    const waiting = await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`);
    step('a stroke on it waits for Save', /^1 unsaved/.test(await chip(page)) && waiting.annotations.every(({ mask: { counts } }) => counts.filter((_, i) => i % 2).reduce((sum, run) => sum + run, 0) === 8000), await chip(page));
    await press(page, 'Control+s');
    const painted = await areas(name);
    step('a stroke of the same class adds to it', painted.car > 8000 && painted.van === 8000, JSON.stringify(painted));
    await stroke('van', [150, 125], [150, 155]);
    await press(page, 'Control+s');
    const over = await areas(name);
    step('one of another takes only what it covers', over.car < painted.car && over.car + over.van === painted.car + painted.van
        && over.van > 8000, JSON.stringify(over));
    await press(page, 'Control+z', 'Control+z', 'Control+s');
    const undone = await areas(name);
    step('undone: as approved', undone.car === 8000 && undone.van === 8000, JSON.stringify(undone));
    await stroke('car', [190, 140], [260, 140]);
    await press(page, 'Control+s');
    const again = await areas(name);
    step('and painted again as before', again.car === painted.car && again.van === 8000, JSON.stringify(again));
});

await session('a mask sent without its box', async () => {
    const name = await proposed('Boxless', [{ label: 'car', mask: mask(100, 100, 100, 80), confidence: 0.9 }]);
    step('it is drawn', await colour(150, 140) !== await colour(500, 500), await colour(150, 140));
    await page.click('#approve-btn');
    await areas(name);
    await stroke('car', [190, 140], [260, 140]);
    await press(page, 'Control+s');
    const painted = await areas(name);
    step('and kept when its class is painted', painted.car > 8000, JSON.stringify(painted));
});

await session('a mask that comes during a stroke', async () => {
    const name = await openShapes(page, 'Meanwhile', 'Semantic Segmentation', []);
    await page.locator('.class-tag-label', { hasText: 'car' }).click();
    await page.click('#brush-mode');
    await page.mouse.move(...await onPage(page, 200, 200));
    await page.mouse.down();
    await page.mouse.move(...await onPage(page, 400, 200), { steps: 4 });
    // As a model's proposal does: one over the first half of the stroke.
    await page.evaluate(async (rle) => {
        const { editor } = await import('/dev/js/editor.js');
        editor.annotations.push({ type: 'mask', label: 'van', mask: rle, x: 150, y: 150, width: 150, height: 100, rotation: 0, isPreannotation: true, confidence: 0.9 });
        editor.annotationsChanged();
    }, mask(150, 150, 150, 100));
    // Alike once the picked class has stopped pulsing.
    const alike = (one, other) => eventually(async () => await colour(one, 200) === await colour(other, 200));
    step('what was painted shows over it', await alike(250, 350), await colour(250, 200));
    await page.mouse.move(...await onPage(page, 500, 200), { steps: 4 });
    await page.mouse.up();
    step('and is kept', await alike(250, 450), await colour(250, 200));
    const { car } = await areas(name);
    const { annotations } = await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`);
    step('from its first pixel on', annotations.find((a) => a.label === 'car')?.bbox[0] < 200 && car > 0, JSON.stringify(annotations.map((a) => [a.label, a.bbox])));
});

await page.goto(`${BASE}/dashboard/`);
await finish();
