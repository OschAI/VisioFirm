/**
 * When the image editor draws its canvas, and how much of it: counted in the
 * browser, as times on a shared machine say little (those are in perf.mjs).
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does, with the modules
 * under /dev/js/ that shapes-lib.mjs looks into.
 */
import { BASE, call, finish, login, openEditor, press, session, step } from './keyboard-lib.mjs';
import { onPage, openShapes } from './shapes-lib.mjs';
import { eventually, hold, nothingFor, settled } from './waits.mjs';

const page = await login('pwuser');

/** Counts what the page does on its canvas: each drawing clears it once, each box drawn moves the origin to it once, and a mask puts its pixels. */
await page.addInitScript(() => {
    const done = { drawings: 0, boxes: 0, pixels: 0 };
    const { clearRect, translate, putImageData } = CanvasRenderingContext2D.prototype;
    CanvasRenderingContext2D.prototype.clearRect = function (...area) {
        if (this.canvas.id === 'labeling-canvas') done.drawings++;
        clearRect.apply(this, area);
    };
    CanvasRenderingContext2D.prototype.translate = function (...to) {
        // On the canvas, or on what is kept beside it for the next drawings.
        if (this.canvas.isConnected) done.boxes++;
        translate.apply(this, to);
    };
    CanvasRenderingContext2D.prototype.putImageData = function (image, ...where) {
        done.pixels += image.width * image.height;
        putImageData.call(this, image, ...where);
    };
    // An emulated screen changes its density without telling the page: the test does.
    const { matchMedia } = window;
    const densities = [];
    window.matchMedia = (query) => {
        const list = matchMedia.call(window, query);
        if (query.includes('resolution')) densities.push(list);
        return list;
    };
    Object.assign(window, { done, densities });
});

const frames = (count) => page.evaluate(async (left) => {
    for (let i = 0; i < left; i++) await new Promise((next) => { requestAnimationFrame(next); });
}, count);
/** What was drawn while `act` ran, and in the frames after it. */
async function drawnBy(act) {
    const before = await page.evaluate(() => ({ ...window.done }));
    await act();
    await frames(4);
    return page.evaluate((then) => Object.fromEntries(
        Object.entries(then).map(([what, count]) => [what, window.done[what] - count])), before);
}
/** Time in which the canvas may draw by itself, or must not. */
const still = () => nothingFor(1000);
/** Wait until nothing is drawn any more: a class picked pulses, and what rests is drawn finely after 300 ms. */
const atRest = () => eventually(() => drawnBy(() => nothingFor(400)), ({ drawings }) => drawings === 0);

/** `count` boxes in rows of 20 over the picture. */
const grid = (count) => Array.from({ length: count }, (_, i) => ({
    label: i % 2 ? 'car' : 'van', bbox: [(i % 20) * 48 + 4, Math.floor(i / 20) * 40 + 4, 40, 32],
}));

await session('nothing draws while nothing moves', async () => {
    const name = await openShapes(page, 'Still', 'Bounding Box', grid(200));
    await call(page, 'PUT', `/projects/${name}/images/shot_1.png/predictions`, {
        predictions: [{ label: 'car', bbox: [500, 500, 60, 60], confidence: 0.9 }], origin: 'model:yolo26n', replace: false,
    });
    await openEditor(page, name);
    await eventually(() => page.locator('#annotation-summary').innerText(), (text) => text.startsWith('1 of 1'));
    await atRest();
    const idle = await drawnBy(() => nothingFor(3000));
    const { drawings } = await page.evaluate(() => window.done);
    step('in 3 seconds, with 200 shapes and a prediction', drawings > 0 && idle.drawings === 0, `${drawings} ${JSON.stringify(idle)}`);

    await page.mouse.move(...await onPage(page, 480, 170));
    await frames(4);
    const [x, y] = await onPage(page, 500, 180);
    const over = await drawnBy(() => page.mouse.move(x, y));
    step('the pointer moving over a shape: one drawing at most', over.drawings <= 1, JSON.stringify(over));
    const along = await drawnBy(() => page.mouse.move(x + 3, y + 3, { steps: 3 }));
    step('and on over the same one: none, as nothing looks different', along.drawings === 0, JSON.stringify(along));

    const wheel = await drawnBy(() => page.evaluate(() => {
        const { left, top } = document.getElementById('labeling-canvas').getBoundingClientRect();
        for (let i = 0; i < 5; i++) {
            document.getElementById('labeling-canvas').dispatchEvent(new WheelEvent('wheel', { deltaY: -100, clientX: left + 300, clientY: top + 300, cancelable: true }));
        }
    }));
    step('five turns of the wheel in one frame: one drawing', wheel.drawings === 1, JSON.stringify(wheel));

    await page.evaluate(() => {
        const { left, top } = document.getElementById('labeling-canvas').getBoundingClientRect();
        for (let i = 0; i < 15; i++) {
            document.getElementById('labeling-canvas').dispatchEvent(new WheelEvent('wheel', { deltaY: -100, clientX: left + 300, clientY: top + 300, cancelable: true }));
        }
    });
    await frames(3);
    const near = await drawnBy(() => page.click('#grid-btn'));
    step('near by, only the shapes in view', near.drawings === 1 && near.boxes > 0 && near.boxes < 60, JSON.stringify(near));
    await page.click('#grid-btn');
    await page.click('#reset-view');
    await atRest();

    await page.click('#select-mode');
    await page.mouse.click(x, y);
    const lit = await drawnBy(still);
    step('the light round a selected shape keeps running', lit.drawings > 5, JSON.stringify(lit));
    await page.emulateMedia({ reducedMotion: 'reduce' });
    await frames(3);
    const calm = await drawnBy(still);
    step('but not for a person who asked for less motion', calm.drawings === 0, JSON.stringify(calm));
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    step('and again when they no longer do', (await drawnBy(still)).drawings > 5);
    await page.click('#viewport-btn-annotation');
    await frames(3);
    const behind = await drawnBy(still);
    step('nor behind the grid of images', behind.drawings === 0, JSON.stringify(behind));
    await page.click('#viewport-btn-grid');
    await atRest();
    await page.mouse.click(...await onPage(page, 500, 180));
    await press(page, 'Control+a');
    await frames(3);
    const free = await drawnBy(still);
    step('nor once it is let go', free.drawings === 0, JSON.stringify(free));
});

await session('what has the canvas drawn again', async () => {
    const name = await openShapes(page, 'Again', 'Bounding Box', grid(40));
    await atRest();
    const size = () => page.evaluate(() => {
        const canvas = document.getElementById('labeling-canvas');
        const { clientWidth, clientHeight } = canvas.parentElement;
        return { fills: canvas.offsetWidth === clientWidth && canvas.offsetHeight === clientHeight, fine: canvas.width / canvas.offsetWidth };
    });
    const once = async (what, act, most = 3) => {
        const drawn = await drawnBy(act);
        step(`${what}: drawn again, and still after`, drawn.drawings >= 1 && drawn.drawings <= most, JSON.stringify(drawn));
        await atRest();
    };
    await once('a class hidden', () => page.locator('.class-tag[data-class="car"] .class-visibility-btn').click());
    await once('the class shown', () => page.locator('.class-tag[data-class="car"] .class-visibility-btn').click());
    await once('the grid', () => page.click('#grid-btn'));
    await once('a preference', () => page.evaluate(() => new BroadcastChannel('vf-preferences').postMessage(
        { ...JSON.parse(document.getElementById('vf-preferences').textContent), show_labels: true })), 4);
    await once('the side panel folded', () => page.click('#side-panel-fold'), 60);
    step('the canvas fills what is left', (await size()).fills, JSON.stringify(await size()));
    await page.click('#side-panel-fold');
    await atRest();
    const zoomed = await page.evaluate(async () => {
        const { viewport } = (await import('/dev/js/editor.js')).editor;
        document.getElementById('labeling-canvas').dispatchEvent(new WheelEvent('wheel', { deltaY: -100, clientX: 600, clientY: 400, cancelable: true }));
        return viewport.zoom;
    });
    // A press before the next drawing would land beside where it was meant.
    const sizes = await page.evaluate(() => new Promise((done) => {
        const [canvas, container] = [document.getElementById('labeling-canvas'), document.querySelector('.image-container')];
        const panel = document.querySelector('.control-panel');
        const height = container.clientHeight;
        new ResizeObserver((_, observer) => {
            if (container.clientHeight === height) return;
            observer.disconnect();
            done([canvas.offsetHeight, container.clientHeight]);
            panel.style.minHeight = '';
        }).observe(container);
        panel.style.minHeight = '140px';
    }));
    step('the canvas has its new size before the next drawing', sizes[0] === sizes[1], sizes.join(' of '));
    await settled(page);
    await once('the classes on more rows', () => page.evaluate(() => { document.querySelector('.control-panel').style.minHeight = '140px'; }));
    step('the canvas fills what is left, as near as before', (await size()).fills
        && await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.viewport.zoom) === zoomed, JSON.stringify(await size()));
    const cdp = await page.context().newCDPSession(page);
    await once('a screen twice as fine', async () => {
        await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 2, mobile: false });
        await page.evaluate(() => window.densities.at(-1)?.dispatchEvent(new Event('change')));
    });
    step('and drawn as finely', (await size()).fine === 2 && (await size()).fills, JSON.stringify(await size()));
    await cdp.send('Emulation.clearDeviceMetricsOverride');
    await atRest();
    await page.click('.ma-rail-btn[data-pane="comments"]');
    await atRest();
    await once('a comment pinned to the picture', async () => {
        await call(page, 'POST', `/projects/${name}/images/shot_1.png/comments`, { body: 'Here', x: 100, y: 100 });
        await page.locator('#comment-body').fill('There');
        await page.locator('#comment-send').click();
        await page.locator('#comment-list .ma-thread').nth(1).waitFor();
    });
});

await session('with a thousand shapes', async () => {
    await openShapes(page, 'Many', 'Bounding Box', Array.from({ length: 1000 }, (_, i) => ({
        label: i % 2 ? 'car' : 'van', bbox: [(i % 40) * 24 + 2, Math.floor(i / 40) * 25 + 2, 20, 20],
    })));
    const labelled = (shown) => page.evaluate((show_labels) => new BroadcastChannel('vf-preferences').postMessage(
        { ...JSON.parse(document.getElementById('vf-preferences').textContent), show_labels }), shown);
    await page.click('#select-mode');
    await page.evaluate(() => {
        const canvas = document.getElementById('labeling-canvas');
        const { left, top } = canvas.getBoundingClientRect();
        for (let i = 0; i < 12; i++) canvas.dispatchEvent(new WheelEvent('wheel', { deltaY: -100, clientX: left + 400, clientY: top + 300, cancelable: true }));
    });
    await labelled(true);
    await atRest();
    const [x, y] = await onPage(page, 400, 300);
    const all = await drawnBy(() => page.click('#grid-btn'));
    await page.click('#grid-btn');
    await atRest();

    const steps = [[-7, -5], [-12, 9], [4, -31], [16, 38], [-9, 6]];
    // In the page: between two steps from here a slow machine may let the view rest.
    const pan = await page.evaluate(async ([from, moves]) => {
        const canvas = document.getElementById('labeling-canvas');
        const send = (type, [clientX, clientY]) => canvas.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, shiftKey: true, clientX, clientY }));
        const before = { ...window.done };
        let to = from;
        send('mousedown', to);
        for (const [dx, dy] of moves) {
            to = [to[0] + dx, to[1] + dy];
            send('mousemove', to);
            for (let i = 0; i < 2; i++) await new Promise((next) => { requestAnimationFrame(next); });
        }
        send('mouseup', to);
        return Object.fromEntries(Object.entries(before).map(([what, count]) => [what, window.done[what] - count]));
    }, [[x, y], steps]);
    step('a step of a pan draws only what comes into view', pan.drawings === steps.length && pan.boxes / steps.length < all.boxes / 2,
        `${JSON.stringify(pan)} of ${JSON.stringify(all)}`);
    const rest = await drawnBy(still);
    step('once it rests, all is drawn, once', rest.drawings === 1 && rest.boxes > pan.boxes / steps.length, JSON.stringify(rest));

    const [cx, cy] = await onPage(page, 396, 312);
    await page.mouse.click(cx, cy);
    step('a shape is selected', await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.selected !== null));
    await frames(5);
    const lit = await drawnBy(still);
    step('the light round it draws that one alone', lit.drawings > 5 && lit.boxes <= lit.drawings * 2, JSON.stringify(lit));
    await page.mouse.move(cx, cy);
    await page.mouse.down();
    await page.mouse.move(cx + 4, cy + 4);
    await frames(3);
    const drag = await drawnBy(async () => {
        for (let i = 0; i < 5; i++) {
            await page.mouse.move(cx + 6 + i, cy + 6);
            await frames(1);
        }
    });
    await page.mouse.up();
    step('and so does dragging it', drag.drawings >= 5 && drag.boxes <= drag.drawings * 2, JSON.stringify(drag));
    const hidden = await drawnBy(() => page.locator('.class-tag[data-class="van"] .class-visibility-btn').click());
    step('a class hidden is gone at once', hidden.boxes > 0, JSON.stringify(hidden));
    await press(page, 'Control+z');
    await labelled(false);
});

await session('the images beside the one in view', async () => {
    const asked = [];
    page.on('request', (request) => {
        const shot = /\/images\/(shot_\d)\.png$/.exec(new URL(request.url()).pathname);
        if (shot) asked.push(shot[1]);
    });
    const about = () => asked.splice(0).sort().join(' ');
    await openShapes(page, 'Beside', 'Bounding Box', [], ['car'], 5);
    await atRest();
    step('opening the first loads the second too', about() === 'shot_1 shot_2');
    const next = async () => {
        await page.click('#next-image-btn');
        await atRest();
    };
    await next();
    step('the second is there already: the third loads', about() === 'shot_3');
    await next();
    step('and so on', about() === 'shot_4');
    step('the third is in view', (await page.locator('.image-info-text').innerText()).startsWith('shot_3'));
    await page.click('#prev-image-btn');
    await atRest();
    step('back: that one was kept', !about().includes('shot_2'));
});

await session('walking fast through the images', async () => {
    const [open, seen] = [new Set(), { most: 0 }];
    const isShot = (request) => /\/images\/shot_\d+\.png$/.test(new URL(request.url()).pathname);
    const [starts, ends] = [(request) => {
        if (isShot(request)) seen.most = Math.max(seen.most, open.add(request).size);
    }, (request) => open.delete(request)];
    await openShapes(page, 'Walk', 'Bounding Box', [], ['car'], 14);
    await atRest();
    // Slow to come: the walk is over before the first is there.
    const { release } = await hold(page, '**/images/shot_*.png', { answer: (route) => route.continue().catch(() => {}) });
    page.on('request', starts);
    for (const end of ['requestfinished', 'requestfailed']) page.on(end, ends);
    for (let i = 0; i < 11; i++) {
        await press(page, 'ArrowRight');
        await settled(page);
    }
    // What is asked for, and the two beside it; one more may be on its way out.
    step('no more pictures on their way than the one and those beside it', seen.most > 0 && seen.most <= 4 && open.size <= 3, `${seen.most}, ${open.size} left`);
    await release();
    const last = await eventually(() => page.locator('.image-info-text').innerText(), (text) => text.startsWith('shot_12') || text.startsWith('shot_7'));
    step('and the last one asked for is shown', await page.locator('#image-position').innerText() === '12 / 14', last);
    page.off('request', starts);
    for (const end of ['requestfinished', 'requestfailed']) page.off(end, ends);
});

await session('a mask changes where it is painted', async () => {
    const [width, height] = [960, 640];
    /** A rectangle as COCO's runs, down the columns. */
    const mask = (x, y, across, down) => ({ size: [height, width], counts: [x * height + y,
        ...Array.from({ length: across - 1 }, () => [down, height - down]).flat(), down, (width - x - across) * height + height - y - down] });
    await openShapes(page, 'Painted', 'Semantic Segmentation', [
        { label: 'car', mask: mask(100, 100, 100, 80) }, { label: 'van', mask: mask(700, 400, 100, 80) }]);
    /** The colours at points over the image, wherever the rows round the canvas have it now. */
    const seen = () => page.evaluate(async () => {
        const { canvas, toCanvasCoords } = (await import('/dev/js/editor.js')).editor;
        const context = canvas.getContext('2d');
        const points = Array.from({ length: 60 * 40 }, (_, i) => toCanvasCoords((i % 60) * 16 + 8, Math.floor(i / 60) * 16 + 8));
        return points.map(({ x, y }) => context.getImageData(x, y, 1, 1).data.join()).join(' ');
    });
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.pickClass('car');
        editor.takeTool('brush');
    });
    const [x, y] = await onPage(page, 300, 300);
    await page.mouse.move(x, y);
    await atRest();
    const before = await seen();
    const part = (drawn) => drawn.pixels > 0 && drawn.pixels < width * height / 4;
    const stroke = await drawnBy(async () => {
        await page.mouse.down();
        await page.mouse.move(x + 5, y + 5);
    });
    step('a stroke of the brush: only its part', part(stroke), JSON.stringify(stroke));
    const more = await drawnBy(async () => {
        await page.mouse.move(x + 10, y + 5);
        await page.mouse.up();
    });
    step('and its end', more.pixels < width * height / 4, JSON.stringify(more));
    step('it shows', await seen() !== before);
    await atRest();
    const undone = await drawnBy(() => page.keyboard.press('Control+z'));
    step('undone: only the masks that changed', part(undone), JSON.stringify(undone));
    await page.mouse.move(x, y);
    await atRest();
    step('and the picture is as before', await seen() === before);
    const other = await drawnBy(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.pickClass('van')));
    step('another class lit up: only where both are', part(other), JSON.stringify(other));
});

await page.goto(`${BASE}/dashboard/`);
await finish();
