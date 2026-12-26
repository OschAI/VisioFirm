/**
 * That the canvas shows every change of the editor's state: after each, it is
 * compared with one drawn anew with nothing kept. A change that does not ask
 * for a drawing, or says that less changed than did, differs.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does, with the modules
 * under /dev/js/ that shapes-lib.mjs looks into.
 */
import { BASE, call, chipSays, finish, login, openEditor, press, session, step } from './keyboard-lib.mjs';
import { againstDrawnAnew, frames, onPage, openShapes } from './shapes-lib.mjs';
import { eventually, nothingFor, settled } from './waits.mjs';

const page = await login('pwuser');
// What moves by itself stands still.
await page.emulateMedia({ reducedMotion: 'reduce' });

const at = (x, y) => onPage(page, x, y);
const selected = () => page.evaluate(async () => {
    const { selected: shape } = (await import('/dev/js/editor.js')).editor;
    return shape && [shape.x, shape.y].map(Math.round).join();
});
const labels = (show_labels) => page.evaluate((shown) => new BroadcastChannel('vf-preferences').postMessage(
    { ...JSON.parse(document.getElementById('vf-preferences').textContent), show_labels: shown }), show_labels);
/** Turn the wheel over a point of the page. */
const wheel = async ([x, y], turns) => {
    await page.mouse.move(x, y);
    for (let i = 0; i < Math.abs(turns); i++) await page.mouse.wheel(0, turns < 0 ? 100 : -100);
};

/** Boxes in rows, some proposed; one larger box by itself, bottom right, to work on. */
async function open(name, count) {
    const [across, room] = count > 100 ? [40, 15] : [10, 60];
    const row = (_, i) => ({ label: i % 2 ? 'car' : 'van', bbox: [(i % across) * room + 2, Math.floor(i / across) * room + 2, room - 5, room - 6] });
    const project = await openShapes(page, name, 'Bounding Box', [...Array.from({ length: count }, row), { label: 'car', bbox: [700, 500, 80, 60] }]);
    await call(page, 'PUT', `/projects/${project}/images/shot_1.png/predictions`, { origin: 'model:yolo26n', replace: false,
        predictions: [{ label: 'car', bbox: [100, 480, 90, 70], confidence: 0.9 }, { label: 'van', bbox: [300, 480, 90, 70], confidence: 0.6 }] });
    await openEditor(page, project);
    await eventually(() => page.locator('#annotation-summary').innerText(), (text) => text.startsWith('2 of 2'));
    await frames(page, 5);
}

/** Every way the state changes, one after another; `most` is how far a colour may be off where layers are laid over one another. */
async function walk(name, count, most) {
    await open(name, count);
    let before = (await againstDrawnAnew(page)).look;
    const shows = async (what, act, looks = true) => {
        await act();
        const { look, ...off } = await againstDrawnAnew(page);
        step(what, off.most <= most && (look !== before) === looks, `${JSON.stringify(off)}${look === before ? ', as before' : ''}`);
        before = look;
    };
    const eye = '.class-tag[data-class="van"] .class-visibility-btn';
    const confidence = (value) => page.evaluate((to) => {
        const slider = document.getElementById('pf-confidence');
        slider.value = to;
        slider.dispatchEvent(new Event('input', { bubbles: true }));
    }, value);
    await shows('the predictions filter', () => confidence('0.8'));
    await shows('and back', () => confidence('0.4'));
    await shows('a class hidden', () => page.locator(eye).click());
    await shows('and shown', () => page.locator(eye).click());
    await page.mouse.move(...await at(850, 300));
    await shows('names', () => labels(true));
    await shows('and none', () => labels(false));
    await shows('the grid', () => page.click('#grid-btn'));
    await shows('and none', () => page.click('#grid-btn'));

    await page.click('#rect-mode');
    await page.mouse.move(...await at(500, 480));
    await page.mouse.down();
    await shows('a rectangle being drawn', async () => page.mouse.move(...await at(560, 520), { steps: 3 }));
    await shows('and larger', async () => page.mouse.move(...await at(600, 560), { steps: 3 }));
    await shows('finished, and selected', () => page.mouse.up());
    await shows('undone', () => press(page, 'Control+z'));
    await shows('redone', () => press(page, 'Control+y'));

    await page.click('#select-mode');
    await shows('a shape selected', async () => page.mouse.click(...await at(145, 515)));
    await shows('another instead', async () => page.mouse.click(...await at(740, 530)));
    await page.mouse.down();
    await shows('dragged', async () => page.mouse.move(...await at(780, 400), { steps: 4 }));
    await shows('and on', async () => page.mouse.move(...await at(840, 330), { steps: 4 }));
    await page.mouse.up();
    await page.mouse.move(...await at(880, 330));
    await page.mouse.down();
    await shows('an edge dragged', async () => page.mouse.move(...await at(920, 330), { steps: 4 }));
    await page.mouse.up();
    await shows('let go of', async () => page.mouse.click(...await at(740, 600)));
    await shows('selected where it is', async () => page.mouse.click(...await at(840, 330)));
    await shows('moved by a key', () => press(page, 'Control+ArrowLeft', 'Control+ArrowLeft', 'Control+ArrowLeft'));
    await shows('of another class', () => page.locator('.class-tag[data-class="van"] .class-tag-label').click());
    await shows('doubled', () => press(page, 'Control+d'));
    await shows('undone twice', () => press(page, 'Control+z', 'Control+z'));

    await shows('nearer', async () => wheel(await at(740, 530), 8));
    await shows('all of it again', () => page.click('#reset-view'));
    await shows('approved', () => page.click('#approve-btn'));
    await shows('the next image', async () => {
        await press(page, 'ArrowRight');
        await eventually(() => page.locator('.image-info-text').innerText(), (text) => text.startsWith('shot_2'));
    });
    await shows('and this one again', async () => {
        await press(page, 'ArrowLeft');
        await eventually(() => page.locator('.image-info-text').innerText(), (text) => text.startsWith('shot_1'));
    });
    // The next session leaves the page, which asks about a save on its way.
    const said = await chipSays(page);
    step('and all is saved', /^(Draft s|S)aved/.test(said), said);
}

await session('every change shows, a few shapes', () => walk('Few', 60, 0));
await session('every change shows, hundreds of shapes', () => walk('Hundreds', 800, 3));

await session('a shape dragged, then clicked', async () => {
    await open('Dragged', 800);
    await page.click('#select-mode');
    await page.mouse.move(...await at(740, 530));
    await page.mouse.down();
    // Frame by frame, nothing said to have changed but by the drag.
    for (const [x, y] of [[745, 520], [780, 450], [840, 330]]) {
        await page.mouse.move(...await at(x, y));
        await frames(page, 2);
    }
    await page.mouse.up();
    await page.mouse.click(...await at(740, 600));
    await page.mouse.click(...await at(740, 540));
    step('where it was, a click picks nothing', await selected() === null, String(await selected()));
    await page.mouse.click(...await at(840, 330));
    step('where it is, the shape', /^80[01],300$/.test(await selected()), String(await selected()));
    await press(page, 'Control+s');
    const said = await chipSays(page); // a draft: two suggestions are not answered
    step('it is saved', said.startsWith('Draft saved'), said);
});

await session('the view at rest after a pan', async () => {
    await open('Rest', 800);
    await labels(true);
    await wheel(await at(400, 200), 7);
    let [x, y] = await at(400, 200);
    await page.keyboard.down('Shift');
    await page.mouse.down();
    for (const [dx, dy] of [[-13, -9], [-31, 17], [22, -41], [9, 53], [-17, -26], [5, 12]]) {
        [x, y] = [x + dx, y + dy];
        await page.mouse.move(x, y);
        await frames(page, 2);
    }
    // Sharp again a moment after the last move.
    await nothingFor(400);
    await settled(page);
    const held = await againstDrawnAnew(page);
    step('still held, it is as if all were drawn', held.pixels === 0, JSON.stringify(held));
    await page.mouse.up();
    await page.keyboard.up('Shift');
});

await page.goto(`${BASE}/dashboard/`);
await finish();
