/**
 * That the frame in hand is the one seen, whatever the video and the network
 * are like: files that begin late or round their times, playing to the end, a
 * slow connection, and pictures that cannot be shown.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, chipSays, finish, login, openVideo, press, problems, refused, session, step, videoIn } from './keyboard-lib.mjs';
import { byServerNote, drag, onPicture, openClip, shownFrame, state, videoProject } from './video-lib.mjs';
import { eventually, hold, nothingFor, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

const page = await login('pwuser');
const note = (text) => page.locator('.vf-note', { hasText: text });
/** The frames shown while going through these, by the keys. */
async function walk(...keys) {
    const seen = [];
    for (const key of keys) {
        await press(page, key);
        await settled(page);
        seen.push(await shownFrame(page));
    }
    return seen;
}
const together = (seen) => seen.every(({ index, pictured }) => index === pictured);
const told = JSON.stringify;
const waits = page.locator('.vv-waiting:not([hidden])');
const FILE = /\/videos\/.*clip\.(mp4|mkv)|clip\.(mp4|mkv)/;

await session('times in whole milliseconds', async () => {
    await openClip(page, 'Matroska', {}, 'clip.mkv');
    const steps = await walk('ArrowRight', 'ArrowRight', 'End', 'ArrowLeft', 'Home');
    step('stepping', together(steps) && steps.map(({ index }) => index).join() === '1,2,19,18,0', told(steps));
    await page.selectOption('#playback-rate', '0.25').catch(() => page.evaluate(() => { document.querySelector('.vv-source').playbackRate = 0.25; }));
    await press(page, 'Space');
    const playing = [];
    await eventually(async () => playing.push(await shownFrame(page)), () => playing.length > 5 && playing.at(-1).index > 2);
    await press(page, 'Space');
    step('playing', together(playing) && playing.at(-1).index > 2, told(playing));
});

await session('played to the end', async () => {
    await openClip(page, 'End');
    for (const rate of [1, 2, 7]) {
        await press(page, 'Home');
        await settled(page);
        await page.evaluate((speed) => { document.querySelector('.vv-source').playbackRate = speed; }, rate);
        await press(page, 'Space');
        await eventually(() => page.evaluate(() => document.querySelector('.vv-source').paused));
        await settled(page);
        const last = await shownFrame(page);
        step(`at ${rate} times the speed it stays on the last frame`, last.index === 19 && last.pictured === 19, told(last));
    }
    await page.evaluate(() => { document.querySelector('.vv-source').playbackRate = 1; });
    await press(page, 'Space');
    const again = await eventually(() => shownFrame(page), ({ index }) => index > 0 && index < 19);
    step('and Space plays it again', again.index < 19 && !(await page.evaluate(() => document.querySelector('.vv-source').paused)), told(again));
});

await session('halted and played at once', async () => {
    const page = await login('pwuser');
    await openClip(page, 'Again');
    await press(page, 'Space');
    // The browser says that it was halted only once it plays again.
    await page.evaluate(() => {
        const key = () => document.body.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', code: 'Space', bubbles: true, cancelable: true }));
        key();
        key();
    });
    await nothingFor(300);
    const goesOn = await page.locator('#play-pause').getAttribute('aria-pressed');
    step('it plays on', goesOn === 'true', goesOn);
    await press(page, 'Space');
    await settled(page);
    step('and stops once it is halted', await page.evaluate(() => document.querySelector('.vv-source').paused));
});

await session('the whole picture at first', async () => {
    await openClip(page, 'Fitted');
    const seen = () => page.evaluate(async () => (await import('/dev/js/video.js')).editor.viewport.zoom);
    const first = await seen();
    await page.click('#reset-view');
    step('a video opens as Fit shows it', first === await seen(), `${first} ${await seen()}`);
});

await session('a picture presented before its seek is over', async () => {
    await openClip(page, 'Early');
    await press(page, '1', 'r');
    // The seek to frame 1 is over only when this says so; its picture is presented before. And the video
    // keeps its data meanwhile, as the standard lets it and Chromium does not.
    await page.evaluate(() => {
        const video = document.querySelector('.vv-source');
        const hush = (event) => event.stopImmediatePropagation();
        window.addEventListener('seeked', hush, true);
        window.over = () => {
            delete video.seeking;
            delete video.readyState;
            window.removeEventListener('seeked', hush, true);
            video.dispatchEvent(new Event('seeked'));
        };
        const go = (key) => document.body.dispatchEvent(new KeyboardEvent('keydown', { key, code: key, bubbles: true, cancelable: true }));
        go('ArrowRight');
        Object.defineProperty(video, 'seeking', { configurable: true, value: true });
        Object.defineProperty(video, 'readyState', { configurable: true, value: HTMLMediaElement.HAVE_ENOUGH_DATA });
        go('ArrowRight');
        // The page has asked for the same picture before, and so hears of it first.
        return new Promise((presented) => { video.requestVideoFrameCallback(() => presented()); });
    });
    await drag(page, [200, 20], [240, 50]);
    await page.mouse.up();
    step('nothing is drawn on 2 over the picture of 1', (await state(page)).boxes.length === 0, told(await state(page)));
    step('and it says what it waits for', await waits.innerText() === 'Loading frame 2…', told(await waits.allInnerTexts()));
    await page.evaluate(() => window.over());
    await settled(page);
    step('then 2 has its own', told(await shownFrame(page)) === told({ index: 2, pictured: 2 }), told(await shownFrame(page)));
    await drag(page, [200, 20], [240, 50]);
    await page.mouse.up();
    step('and is drawn on', (await state(page)).boxes.length === 1, told(await state(page)));
});

await session('a slow connection', async () => {
    const { name } = await videoProject(page, 'Slow');
    const late = await hold(page, FILE);
    await page.goto(`${BASE}/annotation/${name}`, { waitUntil: 'commit' });
    await late.asked;
    // Longer than the page waits for a first frame to be presented.
    await nothingFor(2600);
    await late.release();
    await videoIn(page);
    const steps = await walk('ArrowRight', 'ArrowRight', 'End', 'Home');
    step('the frames are those of the pictures', together(steps), told(steps));
});

await session('a frame whose picture is not here yet', async () => {
    // Nor is the server's, which is asked when a jump takes long.
    await hold(page, /\/picture$/);
    await openClip(page, 'Wait');
    await press(page, '1', 'r');
    await drag(page, [20, 20], [60, 50]);
    await page.mouse.up();
    await page.click('#select-mode');
    await page.mouse.click(...await onPicture(page, 40, 35));
    await press(page, 'Control+c');
    // The seek takes as long as this says: a slow network looks like that from here.
    await page.evaluate(() => {
        const video = document.querySelector('.vv-source');
        const { set, get } = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'currentTime');
        Object.defineProperty(video, 'currentTime', { get, set(time) { window.go = () => { delete video.seeking; set.call(video, time); }; Object.defineProperty(video, 'seeking', { configurable: true, value: true }); } });
    });
    await press(page, '1', 'r', 'ArrowRight');
    step('a longer wait is said', await eventually(() => page.locator('.vv-waiting:not([hidden])', { hasText: 'Loading frame 1' }).count()) === 1);
    const [x, y] = await onPicture(page, 200, 20);
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 60, y + 40, { steps: 3 });
    await page.mouse.up();
    step('nothing is drawn on a frame not seen', (await state(page)).boxes.length === 0 && !(await state(page)).drawing, told(await state(page)));
    await press(page, 'Control+v');
    step('nor pasted', (await state(page)).boxes.length === 0, told(await state(page)));
    await press(page, 'ArrowLeft');
    step('back on the one that is seen, there is nothing to wait for', await waits.count() === 0 && (await state(page)).boxes.length === 1, told(await waits.allInnerTexts()));
    await press(page, 'ArrowRight');
    await page.evaluate(() => window.go());
    await eventually(async () => together([await shownFrame(page)]));
    step('and the word is gone with the picture', await eventually(async () => await page.locator('.vv-waiting:not([hidden])').count() === 0)
        && together([await shownFrame(page)]), told(await shownFrame(page)));
});

await session('a video that cannot be shown', async () => {
    const { name, id } = await videoProject(page, 'Broken');
    // Nor has the server a picture of it.
    for (const frame of [0, 19]) refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/${frame}/picture`);
    await page.route(/\/picture$/, (route) => route.fulfill({ status: 400, json: { error: 'validation_failed', detail: 'Cannot open video' } }));
    // Half a second of silence: it plays, without a picture.
    const silence = Buffer.alloc(44 + 8000);
    silence.write('RIFF', 0); silence.writeUInt32LE(36 + 8000, 4); silence.write('WAVEfmt ', 8); silence.writeUInt32LE(16, 16);
    silence.writeUInt16LE(1, 20); silence.writeUInt16LE(1, 22); silence.writeUInt32LE(8000, 24); silence.writeUInt32LE(16000, 28);
    silence.writeUInt16LE(2, 32); silence.writeUInt16LE(16, 34); silence.write('data', 36); silence.writeUInt32LE(8000, 40);
    await page.route(FILE, (route) => route.fulfill({ contentType: 'audio/wav', body: silence }));
    await page.goto('about:blank');
    await page.goto(`${BASE}/annotation/${name}`);
    step('says so, and what to do', await eventually(() => note('Could not load the video').filter({ hasText: 'cannot show its pictures' }).count()) === 1,
        await page.locator('.vf-tray').innerText().catch(() => ''));
    const over = page.locator('#loading-overlay');
    step('and so does the place of the picture', /Could not load the video/.test(await over.innerText()), await over.innerText());
    await page.unroute(FILE);
    await page.unroute(/\/picture$/);
    await over.getByRole('button', { name: 'Retry' }).click();
    step('and trying again shows it once it can', await eventually(async () => await page.locator('#loading-overlay').isHidden()
        && (await shownFrame(page)).pictured === 0), told(await shownFrame(page)));
    problems.splice(0, problems.length, ...problems.filter((text) => !/MEDIA|media|decode/.test(text)));
});

await session('a video with a hole in it', async () => {
    const { name, id } = await openClip(page, 'Hole', {}, 'damaged.mp4');
    // The server is asked for what the browser cannot decode: it has 7 to 11.
    for (let frame = 12; frame < 20; frame++) refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/${frame}/picture`);
    const go = async (index) => {
        await page.fill('#frame-input', String(index));
        await page.press('#frame-input', 'Enter');
        await settled(page);
        return shownFrame(page);
    };
    const box = async () => {
        await drag(page, [200, 20], [240, 50]);
        await page.mouse.up();
        return (await state(page)).boxes.length;
    };
    await press(page, '1', 'r');
    await go(12);
    step('a frame that cannot be shown says so', await waits.innerText().then((text) => text.startsWith('Frame 12 cannot be shown')), await waits.allInnerTexts().then(told));
    step('and takes no box', await box() === 0, told(await state(page)));
    const good = await go(3);
    step('another frame is shown', together([good]) && good.index === 3 && await waits.count() === 0, told([good, await waits.allInnerTexts()]));
    step('and takes one', await box() === 1, told(await state(page)));
    const past = await go(25);
    step('and so is one past the hole', together([past]) && past.index === 25, told(past));

    await go(15);
    await waits.getByRole('button', { name: 'Retry' }).click();
    await settled(page);
    step('Retry stays on the frame', (await state(page)).index === 15 && await waits.count() === 1, told(await state(page)));
    const steps = await walk('ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowRight', 'ArrowLeft');
    step('it is stepped through', steps.map(({ index }) => index).join() === '16,17,18,19,20,19' && together([steps[4]]), told(steps));

    const at = await page.locator('#timeline-canvas').boundingBox();
    const place = async (index) => page.evaluate(async (i) => { const { editor } = await import('/dev/js/video.js'); return editor.placeOf(i); }, index);
    await page.mouse.move(at.x + await place(2), at.y + 10);
    await page.mouse.down();
    for (let index = 3; index <= 30; index++) await page.mouse.move(at.x + await place(index), at.y + 10);
    await page.mouse.up();
    await settled(page);
    const scrubbed = await eventually(() => shownFrame(page), (now) => now.index === 30 && together([now]));
    step('the timeline scrubs over it', scrubbed.index === 30 && together([scrubbed]), told(scrubbed));

    await go(2);
    await press(page, 'Space');
    const playing = [];
    // The canvas is drawn a moment after a frame comes: twice in a row is no moment.
    const isApart = (one, i) => !together([one]) && playing[i + 1]?.index === one.index && !together([playing[i + 1]]);
    await eventually(async () => {
        const now = await shownFrame(page);
        if (now.index > 26 && now.index < 39) playing.push(now);
        return now.index;
    }, (index) => index === 39);
    step('and it plays past it, to the end', playing.length > 2 && playing.filter(isApart).length === 0 && (await state(page)).index === 39, told([playing, await state(page)]));
    step('saying where it went on', await note('Playing went on from frame').count() === 1);
    await press(page, 'Home', 'Control+s');
    await chipSays(page, /saved/i);
    problems.splice(0, problems.length, ...problems.filter((text) => !/MEDIA|media|decode/.test(text)));
});

await session('a first frame that is presented late', async () => {
    const { name } = await videoProject(page, 'Late', {}, 'late.mp4');
    // A page in the background presents none until it is looked at.
    const tab = await page.context().newPage();
    await tab.addInitScript(() => {
        const real = HTMLVideoElement.prototype.requestVideoFrameCallback;
        const gate = new Promise((open) => { window.look = open; });
        Object.defineProperty(document, 'hidden', { get: () => !window.looked });
        void gate.then(() => document.dispatchEvent(new Event('visibilitychange')));
        HTMLVideoElement.prototype.requestVideoFrameCallback = function (run) {
            return real.call(this, (now, about) => { if (window.looked) run(now, about); else void gate.then(() => { window.looked = true; run(now, about); }); });
        };
    });
    await openVideo(tab, name);
    const early = await state(tab);
    await press(tab, '1', 'r');
    await drag(tab, [200, 20], [240, 50]);
    await tab.mouse.up();
    // Longer than a first picture may take on a page that is looked at.
    await nothingFor(2500);
    step('until then no frame is known, and none is drawn on', early.index === 0 && (await state(tab)).boxes.length === 0, told(await state(tab)));
    await tab.evaluate(() => window.look());
    await settled(tab);
    const seen = [await shownFrame(tab)];
    for (let i = 0; i < 3; i++) {
        await press(tab, 'ArrowRight');
        await settled(tab);
        seen.push(await shownFrame(tab));
    }
    step('then each frame has its own picture', together(seen) && seen.at(-1).index === 3 && await byServerNote(tab).count() === 0, told(seen));
    await tab.close();
});

await finish();
