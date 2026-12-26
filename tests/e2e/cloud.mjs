/**
 * When the 3D view draws its points, what it leaves on the GPU, and what is
 * in hand when a box's answer, or the next scene, comes.
 *
 * Expects `tests/e2e/serve.py` running with its `Room3D` and `Yard3D` projects.
 */
import { BASE, call, finish, login, session, step } from './keyboard-lib.mjs';
import { depthOf } from './late-lib.mjs';
import { pictureOf } from './pixels.mjs';
import { eventually, hold, nothingFor, settled, visit } from './waits.mjs';

const page = await login('pwuser');
// Small, as a machine without a GPU draws each pixel itself.
await page.setViewportSize({ width: 1240, height: 720 });
await page.addInitScript(() => {
    // Frames in which the view was drawn, how often it was in each at most, frames waited for, and what the GPU was given and keeps.
    const did = window.did = { frames: 0, waited: 0, most: 0, calls: 0 };
    const gpu = window.gpu = { buffers: 0, textures: 0, contexts: [] };
    let clears = 0;
    const ask = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (run) => ask((at) => {
        did.waited++;
        run(at);
    });
    const each = () => {
        if (clears) did.frames++;
        did.most = Math.max(did.most, clears);
        clears = 0;
        ask(each);
    };
    ask(each);
    const gl = WebGL2RenderingContext.prototype;
    const around = (name, before) => {
        const real = gl[name];
        gl[name] = function (...args) {
            before.call(this, ...args);
            return real.apply(this, args);
        };
    };
    // The corner with the axes is drawn last, once.
    around('viewport', function (x, y, width, height) { if (width === height && this.isEnabled(this.SCISSOR_TEST) && x === 0) clears++; });
    around('drawArrays', () => { did.calls++; });
    around('drawElements', () => { did.calls++; });
    around('createBuffer', () => { gpu.buffers++; });
    around('deleteBuffer', () => { gpu.buffers--; });
    around('createTexture', () => { gpu.textures++; });
    around('deleteTexture', () => { gpu.textures--; });
    const { getContext } = HTMLCanvasElement.prototype;
    HTMLCanvasElement.prototype.getContext = function (kind, ...rest) {
        const context = getContext.call(this, kind, ...rest);
        if (kind === 'webgl2' && context && !gpu.contexts.includes(context)) gpu.contexts.push(context);
        return context;
    };
});

const PATH = '/projects/Room3D';
const box = (label, cx, cy, side = 0.4) => ({ type: 'box3d', label, box3d: { cx, cy, cz: 0.3, length: side, width: side, height: side, yaw: 0, pitch: 0, roll: 0 } });
const stored = async (name) => (await call(page, 'GET', `${PATH}/images/${name}/annotations`)).annotations;
const inScene = () => page.locator('#view3d-stage').getAttribute('data-scene');
async function openRoom(annotations) {
    for (const name of ['room0.ply', 'room1.ply']) {
        await eventually(async () => (await call(page, 'GET', `${PATH}/scenes/${name}`)).ready);
        await call(page, 'PUT', `${PATH}/images/${name}/annotations`, { draft: true, annotations: name === 'room0.ply' ? annotations : [] });
    }
    await visit(page, `${BASE}/annotation/Room3D`);
    await page.locator('#image-grid .vb-cell', { hasText: 'room0' }).click();
    await eventually(inScene, (name) => name === 'room0.ply');
    await atRest();
}
/** What the view did while `act` ran, and in the frames after it. */
async function drawnBy(act) {
    const before = await page.evaluate(() => { window.did.most = 0; return { ...window.did }; });
    await act();
    await page.evaluate(async () => { for (let i = 0; i < 4; i++) await new Promise((next) => { requestAnimationFrame(next); }); });
    return page.evaluate((then) => ({ frames: window.did.frames - then.frames, calls: window.did.calls - then.calls, most: window.did.most,
        // Not the four waited for above.
        waited: window.did.waited - then.waited - 4 }), before);
}
/** Wait until the camera has come to rest: it glides for a hundred frames, however long each takes. */
const atRest = () => eventually(() => drawnBy(() => nothingFor(250)), ({ frames }) => frames === 0, 120_000);
/** A place on the room's floor, left of the panels that lie over the view. */
const onCloud = async () => {
    const at = await page.locator('#view3d-stage > canvas').boundingBox();
    return [at.x + at.width / 3, at.y + at.height * 0.7];
};

await session('drawn when something changes', async () => {
    await openRoom(Array.from({ length: 200 }, (_, i) => box(i % 2 ? 'crate' : 'drum', (i % 20) / 5 - 2, Math.floor(i / 20) / 5 - 1, 0.1)));
    const idle = await drawnBy(() => nothingFor(3000));
    step('in 3 seconds at rest nothing is drawn, nor a frame waited for', idle.frames === 0 && idle.waited === 0, JSON.stringify(idle));
    for (const button of ['#zoom-in-btn', '#grid-btn', '#grid-btn', '#reset-view']) {
        const once = await drawnBy(() => page.click(button));
        step(`${button}: drawn once`, once.frames === 1 && once.most === 1, JSON.stringify(once));
    }
    const over = await drawnBy(async () => page.mouse.move(...await onCloud(), { steps: 5 }));
    step('the pointer moving over it: not at all', over.frames === 0, JSON.stringify(over));
    const [x, y] = await onCloud();
    const turn = await drawnBy(async () => {
        await page.mouse.down();
        await page.mouse.move(x + 120, y + 40, { steps: 10 });
        await page.mouse.up();
    });
    step('turning it: once a frame at most', turn.frames > 1 && turn.most === 1, JSON.stringify(turn));
    await atRest();
    const after = await drawnBy(() => nothingFor(1000));
    step('and once it has come to rest, no more', after.frames === 0 && after.waited === 0, JSON.stringify(after));
    await page.click('#reset-view');
    await atRest();
});

await session('the memory of the GPU', async () => {
    await call(page, 'PUT', '/projects/Yard3D/images/yard0.png/annotations', { annotations: [box('car', 0, 0, 1)].map((one) => ({ ...one, box3d: { ...one.box3d, cz: 6 } })) });
    await depthOf(page, ['yard0.png', 'yard1.png']);
    await visit(page, `${BASE}/annotation/Yard3D`);
    await page.locator('#image-grid .vb-cell', { hasText: 'yard0' }).click();
    const view = (name) => page.locator(`.view-switch-btn[data-view="${name}"]`);
    const shown = async (name) => {
        await view(name).click();
        await eventually(async () => await view(name).getAttribute('aria-pressed') === 'true' && !(await view(name).isDisabled()));
        await settled(page);
    };
    const held = () => page.evaluate(() => ({ buffers: window.gpu.buffers, textures: window.gpu.textures,
        lost: window.gpu.contexts.map((context) => context.isContextLost()) }));
    await shown('3d');
    const first = await held();
    step('the view has its points, boxes and grid there', first.buffers > 5 && first.lost.join() === 'false', JSON.stringify(first));
    await page.click('#grid-btn');
    await shown('image');
    const left = await held();
    // Two of its own that three.js never lets go of go with the context.
    step('left, it gives all of it back', left.buffers <= 2 && left.lost.join() === 'true', JSON.stringify(left));
    step('and takes its canvas along', await page.locator('#view3d-stage > canvas, .box-view-handles').count() === 0);
    await shown('3d');
    const again = await held();
    step('opened again, it is as it was', again.lost.join() === 'true,false' && again.buffers > 5 && again.buffers <= first.buffers + 2
        && await page.locator('#grid-btn').getAttribute('aria-pressed') === 'false', `${JSON.stringify(first)} ${JSON.stringify(again)}`);
    await page.keyboard.press('ArrowRight');
    await eventually(async () => (await page.locator('.image-info-text').innerText()).startsWith('yard1'));
    await eventually(async () => await view('3d').getAttribute('aria-pressed') === 'true');
    await settled(page);
    const next = await held();
    step('the next image is shown in the same one', next.lost.length === 2 && next.buffers <= again.buffers, JSON.stringify(next));
    await call(page, 'PUT', '/projects/Yard3D/images/yard0.png/annotations', { annotations: [] });
});

await session('another class while a box is fitted', async () => {
    await openRoom([]);
    await page.click('#magic-mode');
    const tag = (name) => page.locator(`.class-tag[data-class="${name}"] .class-tag-label`);
    await tag('crate').click();
    const fitted = { cx: 1, cy: 0.5, cz: 0.25, length: 0.6, width: 0.4, height: 0.5, yaw: 0, pitch: 0, roll: 0 };
    const late = await hold(page, '**/click-box', { answer: (route) => route.fulfill({ json: fitted }) });
    await page.mouse.click(...await onCloud());
    await late.asked;
    await tag('drum').click();
    await late.release();
    const labels = await eventually(async () => (await stored('room0.ply')).map((a) => a.label).join(), Boolean);
    step('it has the class it was clicked in', labels === 'crate', labels);
});

await session('a box held to the next scene', async () => {
    await openRoom([box('crate', 1, 0.5)]);
    const across = async (name) => (await stored(name)).map(({ box3d }) => box3d.width.toFixed(2)).join();
    // The box tool of a scene selects with a plain click; its first box is under Tab.
    await page.click('#select-mode');
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.select(editor.annotations[0]);
    });
    await page.locator('#box-view-top').waitFor();
    await atRest();
    // The right edge's handle: its width across the panel, with the room the view leaves round it.
    const top = await page.locator('#box-view-top').boundingBox();
    const [x, y] = [top.x + top.width / 2 + Math.min(top.width, top.height) / 1.6 / 2, top.y + top.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 25, y, { steps: 5 });
    const wide = Number(await page.locator('#box3d-width').inputValue());
    step('it is wider while it is dragged', wide > 0.45, String(wide));
    await page.keyboard.press('ArrowRight');
    await eventually(inScene, (name) => name === 'room1.ply');
    await page.mouse.move(x + 60, y, { steps: 3 });
    await page.mouse.up();
    const saved = await eventually(() => across('room0.ply'), (width) => width !== '0.40');
    step('what the drag did stays with its scene, saved', Math.abs(Number(saved) - wide) < 0.011, `${saved}, ${wide}`);
    step('and the next has none of it', await across('room1.ply') === '', await across('room1.ply'));
});

/** Take the box in the middle of the top view to the right by 30 pixels, and let it go. */
async function dragAcross() {
    await openRoom([box('drum', 0, 0.2)]);
    await page.click('#select-mode');
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.select(editor.annotations[0]);
    });
    await page.locator('#box-view-top').waitFor();
    await atRest();
    const top = await page.locator('#box-view-top').boundingBox();
    const [x, y] = [top.x + top.width / 2, top.y + top.height / 2];
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 15, y, { steps: 3 });
    await settled(page);
    await page.mouse.move(x + 30, y, { steps: 3 });
    await settled(page);
    return [x + 30, y];
}

await session('a drag while the page moves', async () => {
    await openRoom([]);
    const heights = () => page.evaluate(() => ['#view3d-stage', '#view3d-stage > canvas'].map((it) => document.querySelector(it).clientHeight));
    const [x, y] = await dragAcross();
    // What is unsaved is said above the view, which may take a line more there; this makes sure of it.
    await page.locator('#view3d-stage').evaluate((stage) => { stage.style.marginTop = '40px'; });
    await settled(page);
    await page.mouse.move(x + 1, y);
    await page.mouse.up();
    const [{ box3d }] = await eventually(() => stored('room0.ply'), ([one]) => one?.box3d.cx !== 0 || one?.box3d.cy !== 0.2);
    step('across, it moves along that side alone', Math.abs(box3d.cz - 0.3) < 0.002, JSON.stringify(box3d));
    // Once stored, the line above it may come or go again: it follows a frame later.
    const [stage, canvas] = await eventually(heights, ([room, taken]) => room === taken);
    step('and the view takes the room there is', stage === canvas, `${stage} ${canvas}`);
});

await session('a box let go in a side view', async () => {
    await page.setViewportSize({ width: 1440, height: 800 });
    await dragAcross();
    await page.mouse.up();
    await page.mouse.move(5, 5);
    await atRest();
    const top = await page.locator('#box-view-top').boundingBox();
    const look = () => pictureOf(page, top);
    const seen = await look();
    await page.click('#grid-btn');
    await page.click('#grid-btn');
    await page.mouse.move(5, 5);
    await atRest();
    step('is in the middle of the view again', seen === await look());
    await page.setViewportSize({ width: 1240, height: 720 });
});

await session('a number still being typed', async () => {
    await openRoom([box('drum', 0, 0.2)]);
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.select(editor.annotations[0]);
    });
    await atRest();  // the view takes the selection over with its next frame
    const fold = page.locator('#view3d-panel-fold');  // folded where it would cover a narrow scene
    if (await fold.getAttribute('aria-expanded') === 'false') await fold.click();
    await page.locator('#box3d-width').fill('0.9');
    await page.keyboard.press('Control+s');
    const width = async () => (await stored('room0.ply'))[0].box3d.width;
    step('Ctrl+S takes it in', await eventually(width, (value) => value === 0.9) === 0.9, String(await width()));
});

await page.goto(`${BASE}/dashboard/`);
await finish();
