/**
 * When the video editor draws its canvas and its timeline: once for each
 * frame that is shown, and not while nothing moves; and that each shows every
 * change, by comparing it with one drawn anew.
 *
 * Expects `tests/e2e/serve.py` running, with the modules of /dev/js/, as keyboard.mjs does.
 */
import { call, finish, login, openVideo, press, session, step } from './keyboard-lib.mjs';
import { againstDrawnAnew, frames } from './shapes-lib.mjs';
import { countDrawings, drag, drawnBy, onPicture, openClip, shownFrame, videoProject, watchBoxes } from './video-lib.mjs';
import { eventually, nothingFor, settled } from './waits.mjs';

const page = await login('pwuser');
await page.emulateMedia({ reducedMotion: 'reduce' });
await countDrawings(page);

const count = (act) => drawnBy(page, act);
const told = (counts) => JSON.stringify(counts);
const timeline = async (part, y = 10) => {
    const at = await page.locator('#timeline-canvas').boundingBox();
    return [at.x + 104 + (at.width - 104) * part, at.y + y];
};
/** Play until so many frames have been presented. */
async function play(shown) {
    const presented = () => page.evaluate(() => window.did.presented);
    const before = await presented();
    await page.click('#play-pause');
    await eventually(presented, (now) => now - before >= shown);
    await page.click('#play-pause');
}
/** Nothing is drawn, playing draws each frame presented once, and scrubbing each at most once. */
async function drawnOnce() {
    const idle = await count(() => nothingFor(3000));
    step('in 3 seconds at rest nothing is drawn, nor a frame waited for', idle.canvas + idle.timeline + idle.waited === 0, told(idle));
    await page.click('#loop-btn');
    const playing = await count(() => play(25));
    // Pausing goes to the middle of its frame: once more.
    step('playing draws each presented frame once', playing.presented > 5 && playing.most === 1
        && playing.canvas <= playing.presented + 3 && playing.timeline <= playing.presented + 3, told(playing));
    await page.click('#loop-btn');
    await settled(page);
    await page.mouse.move(...await timeline(0.05));
    await page.mouse.down();
    const scrubbing = await count(async () => { for (let i = 0; i < 60; i++) await page.mouse.move(...await timeline(0.05 + i / 70)); });
    step('scrubbing draws at most once a frame', scrubbing.canvas > 0 && scrubbing.most === 1, told(scrubbing));
    await page.mouse.up();
    await settled(page);
    const after = await count(() => nothingFor(1000));
    step('and once let go of, no more', after.canvas + after.timeline + after.waited === 0, told(after));
    return { playing, scrubbing };
}

/** Whether a change shows on both canvases as it does when they are drawn anew, and `looks` names those it is seen on. */
function comparing() {
    const before = {};
    return async (what, act, looks = 'canvas timeline') => {
        await act();
        await settled(page);
        for (const which of ['canvas', 'timeline']) {
            const { look, ...off } = await againstDrawnAnew(page, 'video', which);
            step(`${what}: the ${which}`, off.pixels === 0 && (look !== before[which]) === looks.includes(which),
                `${told(off)}${look === before[which] ? ', as before' : ''}`);
            before[which] = look;
        }
    };
}

await session('drawn when something changes', async () => {
    await openClip(page, 'Drawn');
    await drawnOnce();
    for (const button of ['#zoom-in-btn', '#grid-btn', '#grid-btn', '#reset-view']) {
        const once = await count(() => page.click(button));
        step(`${button}: the canvas is drawn once, the timeline not at all`, once.canvas === 1 && once.timeline === 0, told(once));
    }
    await page.mouse.move(...await onPicture(page, 20, 20));
    const over = await count(async () => page.mouse.move(...await onPicture(page, 200, 200), { steps: 10 }));
    step('the pointer moving over it: not at all', over.canvas + over.timeline === 0, told(over));
});

await session('two hundred tracks over 5,000 frames', async () => {
    const { name, id } = await videoProject(page, 'Long');
    const [one] = await call(page, 'GET', `/projects/${name}/videos/${id}/frames`);
    const byFrame = {};
    for (let t = 0; t < 200; t++) {
        for (let k = 0; k < 1000; k++) {
            const key = k % 25 === 0;
            const box = { id: t * 1000 + k, label: t % 2 ? 'box' : 'van', type: 'rect', bbox: [(t * 37 + k / 4) % 280, (t * 53) % 200, 30, 20], track_id: t + 1,
                          ...(key ? {} : { confidence: 1, origin: 'tracker:cv2' }) };
            (byFrame[(t * 25 + k) % 5000] ??= { annotations: [], predictions: [] })[key ? 'annotations' : 'predictions'].push(box);
        }
    }
    await page.route(`**/videos/${id}/frames`, (r) => r.fulfill({ json: Array.from({ length: 5000 }, (_, n) => ({ ...one, id: n + 1, frame_number: n, timestamp: n / 10, seek_to: (n + 0.5) / 10 })) }));
    await page.route(`**/videos/${id}/annotations`, (r) => r.fulfill({ json: byFrame }));
    await page.route(`**/videos/${id}/tracks`, (r) => r.fulfill({ json: Array.from({ length: 200 }, (_, t) => (
        { id: t + 1, video_id: id, label: t % 2 ? 'box' : 'van', attributes: {}, created_by: 1, created_at: null })) }));
    // The clip has 20 frames: behind them the server is asked, and has the last for all.
    await page.route(`**/videos/${id}/frames/*/picture`, (r) => r.continue({ url: r.request().url().replace(/\d+\/picture$/, '19/picture') }));
    await openVideo(page, name);
    const steps = await count(async () => {
        for (let i = 0; i < 8; i++) {
            await page.keyboard.press('ArrowRight');
            await settled(page);
        }
    });
    step('a step draws the canvas twice at most, the playhead with it', steps.canvas <= 16 && steps.most === 1, told(steps));
    step('and none of the rows of the timeline again', steps.calls / 8 < 1500, `${Math.round(steps.calls / 8)} calls a step`);
    await drawnOnce();
    await press(page, 'Home');
    const shows = comparing();
    await shows('its first frame', async () => undefined);
    await shows('the timeline nearer', async () => {
        await page.mouse.move(...await timeline(0.3, 50));
        await page.keyboard.down('Control');
        await page.mouse.wheel(0, -100);
        await page.mouse.wheel(0, -100);
        await page.keyboard.up('Control');
    }, 'timeline');
    await shows('and scrolled', () => page.mouse.wheel(0, 90), 'timeline');
    await shows('a jump out of it', () => press(page, 'Shift+ArrowRight', 'Shift+ArrowRight', 'Shift+ArrowRight'));
    await page.unrouteAll();
});

await session('every change shows', async () => {
    const { name, id } = await videoProject(page, 'Shown');
    const box = (label, x) => ({ type: 'rect', label, bbox: [x, 170, 50, 40] });
    for (const [frame, annotations] of [[0, [box('van', 200)]], [6, [box('box', 60)]]]) {
        await call(page, 'PUT', `/projects/${name}/videos/${id}/frames/${frame}/annotations`, { annotations, draft: true });
    }
    await openVideo(page, name);
    const shows = comparing();
    await shows('opened', async () => undefined);
    await shows('a step', () => press(page, 'ArrowRight'));
    await shows('and back', () => press(page, 'ArrowLeft'));
    await shows('a class picked, and the pointer elsewhere', async () => {
        await press(page, '1');
        await page.mouse.move(...await onPicture(page, 150, 20));
    }, '');
    await page.click('#rect-mode');
    await shows('a rectangle being drawn', () => drag(page, [100, 20], [140, 50]), 'canvas');
    await shows('and larger', async () => page.mouse.move(...await onPicture(page, 170, 55)), 'canvas');
    await shows('finished: selected, and a keyframe more', () => page.mouse.up());
    await shows('undone', () => press(page, 'Control+z'));
    await page.click('#select-mode');
    await shows('selected', async () => page.mouse.click(...await onPicture(page, 220, 190)), 'canvas');
    step('and the name of its row stands out', await eventually(() => page.locator('#track-names .is-selected').count()) === 1);
    await shows('dragged', () => drag(page, [220, 190], [240, 120]), 'canvas');
    await page.mouse.up();
    await shows('a corner dragged', () => drag(page, [270, 140], [300, 160]), 'canvas');
    await page.mouse.up();
    await shows('let go of', () => press(page, 'Escape'), 'canvas');
    await shows('nearer', () => page.click('#zoom-in-btn'), 'canvas');
    await shows('all of it', () => page.click('#reset-view'), 'canvas');
    await shows('the grid', () => page.click('#grid-btn'), 'canvas');
    await shows('none', () => page.click('#grid-btn'), 'canvas');
    await shows('a range', () => press(page, 'i', 'ArrowRight', 'ArrowRight', 'o'));
    await shows('no range', () => press(page, 'Escape'), 'timeline');
    await shows('a jump', () => press(page, 'End'));
    await shows('a window of another size', () => page.setViewportSize({ width: 1200, height: 800 }));
    await page.setViewportSize({ width: 1440, height: 900 });
    await eventually(() => count(() => nothingFor(250)), ({ canvas }) => canvas === 0);
});

await session('boxes belong to the picture under them', async () => {
    const { name, id } = await videoProject(page, 'Belong');
    for (let n = 0; n < 20; n++) {
        await call(page, 'PUT', `/projects/${name}/videos/${id}/frames/${n}/annotations`, { annotations: [{ type: 'rect', label: 'box', bbox: [40 + 5 * n, 165, 100, 60] }], draft: true });
    }
    await openVideo(page, name);
    const watch = await watchBoxes(page);
    const apart = async (what) => {
        const { samples, apart: list } = await watch.seen();
        step(what, samples > 10 && list.length === 0, `${list.length} of ${samples}: ${list.slice(0, 6).join(' ')}`);
    };
    for (const key of ['ArrowRight', 'ArrowRight', 'End', 'ArrowLeft', 'Home', 'End', 'Home']) {
        await press(page, key);
        await frames(page, 3);
    }
    await apart('stepping and jumping');
    await page.mouse.move(...await timeline(0.02));
    await page.mouse.down();
    for (let i = 0; i < 40; i++) await page.mouse.move(...await timeline(0.02 + i / 42));
    for (let i = 40; i > 0; i--) await page.mouse.move(...await timeline(0.02 + i / 42));
    await page.mouse.up();
    await apart('scrubbing');
    for (const rate of ['0.5', '2']) {
        await page.evaluate((value) => {
            const select = document.getElementById('playback-rate');
            select.value = value;
            select.dispatchEvent(new Event('change'));
        }, rate);
        await press(page, 'Home');
        await play(8);
        await apart(`playing at ${rate}`);
        const at = await shownFrame(page);
        step('and stopped, the frame in hand is the one seen', at.index === at.pictured, told(at));
    }
    await watch.end();
});

await session('the first class is picked', async () => {
    const { name } = await openClip(page, 'First');
    const drawn = () => page.evaluate(async () => (await import('/dev/js/video.js')).editor.annotations.map(({ label }) => label).join());
    const marked = () => page.locator('.classes-bottom .class-tag.selected').evaluateAll((tags) => tags.map((tag) => tag.dataset.class).join());
    const draw = async (x) => {
        await page.click('#rect-mode');
        await drag(page, [x, 170], [x + 50, 210]);
        await page.mouse.up();
        await settled(page);
        return drawn();
    };
    step('a video opens with its first class marked', await marked() === 'box', await marked());
    const first = await draw(20);
    step('so the first box is kept, and is of that class', first === 'box', first);
    await page.locator('.classes-bottom .class-tag-label').first().click();
    const again = await draw(90);
    step('a click on the class in hand keeps it', await marked() === 'box' && again === 'box,box', `${await marked()}: ${again}`);
    await press(page, '1');
    step('so does its key', await marked() === 'box', await marked());
    await press(page, '2');
    const other = await draw(160);
    step('another class is for the next box', await marked() === 'van' && other === 'box,box,van', `${await marked()}: ${other}`);
    await press(page, 'Control+s');
    await settled(page);
    await openVideo(page, name);
    step('opened again, it begins with the first class, and nothing is renamed', await marked() === 'box' && await drawn() === other,
        `${await marked()}: ${await drawn()}`);
});

await finish();
