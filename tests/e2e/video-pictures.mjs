/**
 * That a browser which shows another picture than that of the frame, or none,
 * gets the server's: around the keyframes of HEVC, behind an error, where the
 * beginning is damaged, and where a jump takes long. And that nothing is drawn
 * on while the right one is not there. Sessions with real clips run in both
 * Chromiums: the headless shell, and the whole one, which decodes otherwise.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { browser, call, finish, login, openVideo, press, problems, refused, session, step } from './keyboard-lib.mjs';
import { PICTURE, apart, byServerNote, drag, drawBox, goToFrame, openClip, shownFrame, state, videoProject, waitingNote } from './video-lib.mjs';
import { eventually, hold, launch, nothingFor, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

const told = JSON.stringify;
const upTo = (count) => Array.from({ length: count }, (_, index) => index);
const isAt = (seen, index) => seen.index === index && seen.pictured === index;
/** The errors that a browser logs for a file it fails at, and for a request that a session stops. */
const forgive = (pattern) => problems.splice(0, problems.length, ...problems.filter((text) => !pattern.test(text)));

/** Run it in each Chromium: `run(page, which)`. */
async function inBoth(run) {
    // It has the HEVC of the system, if that has it; the shell never does.
    const whole = await launch({ channel: 'chromium' });
    for (const [which, from] of [['shell', browser], ['whole', whole]]) {
        const page = await login('pwuser', from);
        await run(page, which);
        await page.context().close();
    }
    await whole.close();
}
const countAsked = (page) => {
    const asked = { count: 0 };
    page.on('request', (request) => { if (PICTURE.test(request.url())) asked.count++; });
    return asked;
};
const isPlayed = (page) => page.evaluate(() => document.querySelector('.vv-source').videoWidth > 0);

/** The jumps of the page take as long as `window.slow` says, in ms, once each; for ever if it is Infinity. */
const slowJumps = (page) => page.addInitScript(() => {
    const of = (name) => Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, name);
    const [time, seeking] = [of('currentTime'), of('seeking')];
    window.slow = [];
    Object.defineProperty(HTMLMediaElement.prototype, 'seeking', { get() { return this.isLate || seeking.get.call(this); } });
    Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', {
        get() { return time.get.call(this); },
        set(to) {
            const wait = window.slow.shift();
            if (!wait) {
                time.set.call(this, to);
                return;
            }
            this.isLate = true;
            if (wait !== Infinity) setTimeout(() => { this.isLate = false; time.set.call(this, to); }, wait);
        },
    });
    const { load } = HTMLMediaElement.prototype;
    HTMLMediaElement.prototype.load = function () {
        this.isLate = false;
        load.call(this);
    };
});

await session('pictures stored after a keyframe and shown before it', () => inBoth(async (page, which) => {
    await openClip(page, `Groups${which}`, {}, 'open-groups.mp4');
    const plays = await isPlayed(page);
    console.log(`        ${which} ${plays ? 'plays HEVC' : 'does not play HEVC'}`);
    step(`${which}: says when it cannot play it`, await byServerNote(page).count() === (plays ? 0 : 1));
    const forwards = await apart(page, upTo(30));
    step(`${which}: each frame has its own picture`, forwards.length === 0, told(forwards));
    const back = await apart(page, upTo(30).reverse());
    step(`${which}: and backwards`, back.length === 0, told(back));
}));

await session('a video that the browser shows rightly', () => inBoth(async (page, which) => {
    const asked = countAsked(page);
    await openClip(page, `Right${which}`);
    const wrong = await apart(page, [1, 2, 3, 2, 0, 0, 19, 12, 12]);
    step(`${which}: each frame has its own picture`, wrong.length === 0, told(wrong));
    for (let i = 0; i < 12; i++) await press(page, i % 3 ? 'ArrowLeft' : 'ArrowRight');
    await press(page, 'Home', 'Space');
    await eventually(() => shownFrame(page), ({ index }) => index > 3);
    await press(page, 'Space', 'Space', 'Space');
    await settled(page);
    const seen = await shownFrame(page);
    step(`${which}: played and stopped as well`, isAt(seen, seen.index), told(seen));
    // One jump is dropped by playing: longer after it than a jump may take, it is no failure.
    await page.fill('#frame-input', '5');
    await page.press('#frame-input', 'Enter');
    await page.evaluate(() => document.activeElement.blur());
    await press(page, 'Space');
    await nothingFor(4300);
    step(`${which}: and gone to after that`, isAt(await goToFrame(page, 7), 7), told(await shownFrame(page)));
    step(`${which}: and the server is never asked`, asked.count === 0, `${asked.count} asked for`);
}));

await session('a seek that shows another picture', async () => {
    const page = await login('pwuser');
    // As Chromium with HEVC: going to one of the three frames before frame 10, it shows that of 10.
    await page.addInitScript(() => {
        const { set, get } = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'currentTime');
        Object.defineProperty(HTMLMediaElement.prototype, 'currentTime', {
            get() { return this.askedFor ?? get.call(this); },
            set(time) {
                const frame = (time - window.begin) * 10;
                this.askedFor = time;
                set.call(this, frame > 7 && frame < 10 ? window.begin + 1.05 : time);
            },
        });
        const real = HTMLVideoElement.prototype.requestVideoFrameCallback;
        HTMLVideoElement.prototype.requestVideoFrameCallback = function (run) {
            return real.call(this, (now, about) => {
                window.begin ??= about.mediaTime;
                run(now, about);
            });
        };
    });
    await openClip(page, 'Beside');
    await press(page, '1', 'r');
    const late = await hold(page, PICTURE);
    await page.fill('#frame-input', '8');
    await page.press('#frame-input', 'Enter');
    step('it says that it waits', await eventually(() => waitingNote(page).innerText(), (text) => text === 'Loading frame 8…') === 'Loading frame 8…');
    step('nothing is drawn meanwhile', await drawBox(page) === 0, told(await state(page)));
    step('another frame is shown at once', isAt(await goToFrame(page, 5), 5), told(await shownFrame(page)));
    await late.release();
    step('and stays when the picture of 8 comes', isAt(await shownFrame(page), 5), told(await shownFrame(page)));
    const wrong = await apart(page, [8, 7, 9, 10, 9, 8, 11, 6]);
    step('each frame has its own picture', wrong.length === 0, told(wrong));
    await goToFrame(page, 8);
    step('and is drawn on', await drawBox(page) === 1, told(await state(page)));

    await page.route(PICTURE, (route) => route.abort());
    await goToFrame(page, 9);
    step('without the server it says so', (await waitingNote(page).innerText()).startsWith('Frame 9 did not arrive'), told(await waitingNote(page).allInnerTexts()));
    step('and takes no box', await drawBox(page) === 0, told(await state(page)));
    await page.unroute(PICTURE);
    await waitingNote(page).getByRole('button', { name: 'Retry' }).click();
    await settled(page);
    forgive(/ERR_FAILED/);
    step('Retry shows it', isAt(await shownFrame(page), 9), told(await shownFrame(page)));
});

await session('a file whose pictures the browser fails at', () => inBoth(async (page, which) => {
    await openClip(page, `Never${which}`, {}, 'never-there.mp4');
    const wrong = await apart(page, [25, 26, 27, 3, 14]);
    step(`${which}: each frame has its own picture`, wrong.length === 0, told(wrong));
    step(`${which}: from the first it fails at they are the server's, and that is said`, !await isPlayed(page) && await byServerNote(page).count() === 1);
    await goToFrame(page, 14);
    await press(page, 'Space');
    const last = await eventually(() => shownFrame(page), ({ pictured }) => pictured === 29);
    step(`${which}: and it plays to its end`, isAt(last, 29), told(last));
    forgive(/decode|media/i);
}));

await session('a hole in the file', () => inBoth(async (page, which) => {
    const { name, id } = await openClip(page, `Hole${which}`, {}, 'damaged.mp4');
    for (let frame = 12; frame < 20; frame++) refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/${frame}/picture`);
    await press(page, '1', 'r');
    await goToFrame(page, 15);
    step(`${which}: a frame in it is damaged`, (await waitingNote(page).innerText()).startsWith('Frame 15 cannot be shown'), told(await waitingNote(page).allInnerTexts()));
    step(`${which}: and takes no box`, await drawBox(page) === 0, told(await state(page)));
    step(`${which}: the browser goes on showing the others`, (await apart(page, [25, 3, 30, 6])).length === 0 && await isPlayed(page), told(await shownFrame(page)));
    await press(page, 'End', 'ArrowLeft', 'ArrowLeft', 'Space');
    const end = await eventually(() => shownFrame(page), ({ pictured }) => pictured === 39);
    step(`${which}: and plays`, isAt(end, 39), told(end));
    await goToFrame(page, 15);
    await press(page, 'Space');
    const past = await eventually(() => shownFrame(page), ({ index, pictured }) => index > 19 && index === pictured);
    step(`${which}: from a frame without a picture it plays on past the hole`, past.pictured > 19, told([past, await page.locator('.vf-note').allInnerTexts()]));
    await press(page, 'Space');
    const before = await apart(page, [9, 10, 25]);
    step(`${which}: the server has those before the hole`, before.length === 0, told(before));
    forgive(/decode|media/i);
}));

await session('a damaged beginning that the browser passes over', () => inBoth(async (page, which) => {
    const { name, id } = await openClip(page, `Begin${which}`, {}, 'groups-beginning.mp4');
    for (let frame = 0; frame < 10; frame++) refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/${frame}/picture`);
    step(`${which}: it says how it is shown`, await byServerNote(page).count() === 1);
    const wrong = await apart(page, [13, 10, 19, 20, 29]);
    step(`${which}: the frames are counted as by the server`, wrong.length === 0, told(wrong));
    await goToFrame(page, 4);
    step(`${which}: one of the beginning cannot be shown`, (await waitingNote(page).innerText()).startsWith('Frame 4 cannot be shown'), told(await waitingNote(page).allInnerTexts()));
    forgive(/ 400 .*\/frames\/0\/picture/);
}));

await session('keys pressed while a video opens', async () => {
    const whole = await launch({ channel: 'chromium' });
    const page = await login('pwuser', whole);
    const { name } = await videoProject(page, 'Opening', {}, 'clip.mp4', 'groups-beginning.mp4');
    const videos = await call(page, 'GET', `/projects/${name}/videos`);
    const { id } = videos.find((video) => video.name.startsWith('groups'));
    for (let frame = 0; frame < 10; frame++) refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/${frame}/picture`);
    await openVideo(page, name);
    const [notes, seen] = [[], []];
    for (let i = 0; i < 10; i++) {
        await page.locator('.video-item', { hasText: 'clip' }).click();
        await settled(page);
        await page.locator('.video-item', { hasText: 'groups' }).click();
        await page.evaluate(async (plays) => {
            document.activeElement.blur();
            const key = (code) => document.body.dispatchEvent(new KeyboardEvent('keydown', { key: code === 'Space' ? ' ' : code, code, bubbles: true, cancelable: true }));
            while (!document.querySelector('#loading-overlay').hidden) {
                key('ArrowRight');
                key('ArrowLeft');
                if (plays) key('Space');
                await new Promise((next) => { requestAnimationFrame(next); });
            }
        }, i % 3 === 2);
        await settled(page);
        seen.push(await shownFrame(page));
        notes.push(await waitingNote(page).count());
    }
    step('the first frame has none of another', notes.every((count) => count === 1), told([notes, seen]));
    await press(page, '1', 'r');
    step('and takes no box', await drawBox(page) === 0, told(await state(page)));
    step('it is said once each time how the video is shown', await byServerNote(page).count() <= 10, `${await byServerNote(page).count()} notes`);
    const wrong = await apart(page, [13, 10, 29]);
    step('the others have their own', wrong.length === 0, told(wrong));
    forgive(/ 400 .*\/frames\/\d+\/picture/);
    await whole.close();
});

await session('a damaged beginning', () => inBoth(async (page, which) => {
    const { name, id } = await openClip(page, `Start${which}`, {}, 'no-beginning.mp4');
    for (const frame of upTo(5)) refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/${frame}/picture`);
    step(`${which}: it opens, and says how it is shown`, await byServerNote(page).count() === 1);
    await press(page, '1', 'r');
    await goToFrame(page, 2);
    step(`${which}: a frame without a picture says so`, (await waitingNote(page).innerText()).startsWith('Frame 2 cannot be shown'), told(await waitingNote(page).allInnerTexts()));
    step(`${which}: and takes no box`, await drawBox(page) === 0, told(await state(page)));
    const wrong = await apart(page, upTo(20).slice(5));
    step(`${which}: all others have their own`, wrong.length === 0, told(wrong));
    step(`${which}: and take one`, await drawBox(page) === 1, told(await state(page)));
    // It was asked for the first one while it opened.
    forgive(/ 400 .*\/frames\/0\/picture/);
    await press(page, 'Control+s');
    await settled(page);
}));

await session('no picture is presented at all', async () => {
    const page = await login('pwuser');
    await page.addInitScript(() => { HTMLVideoElement.prototype.requestVideoFrameCallback = () => 0; });
    await openClip(page, 'Unseen');
    const first = await eventually(() => shownFrame(page), ({ pictured }) => pictured === 0);
    step('after a while the server is asked', isAt(first, 0) && await byServerNote(page).count() === 1, told(first));
    const wrong = await apart(page, [7, 19, 3]);
    step('and for the others', wrong.length === 0, told(wrong));
});

await session('a picture that is there before it is told of', async () => {
    const shows = async (name, prepare) => {
        const page = await login('pwuser');
        const asked = countAsked(page);
        await page.addInitScript(prepare);
        await openClip(page, name);
        const wrong = await apart(page, [1, 7, 6, 19, 3]);
        await page.context().close();
        return [wrong.length, asked.count];
    };
    const untold = await shows('Early', () => {
        const real = HTMLVideoElement.prototype.requestVideoFrameCallback;
        // Only the first picture is told of.
        HTMLVideoElement.prototype.requestVideoFrameCallback = function (run) {
            return this.wasTold ? 0 : real.call(this, (now, about) => { this.wasTold = true; run(now, about); });
        };
    });
    // Waited for, all five would be asked of the server in the end; on a slow machine one may be.
    step('it is not waited for', untold[0] === 0 && untold[1] <= 1, told(untold));
    const later = await shows('Later', () => { delete window.VideoFrame; });
    step('a browser that cannot be asked tells it', told(later) === '[0,0]', told(later));
    const other = await shows('Other', () => {
        const Real = window.VideoFrame;
        window.VideoFrame = function (video) {
            const real = new Real(video);
            return { timestamp: real.timestamp + 2e5, close: () => real.close() };
        };
    });
    step('another one is no answer: it is told', told(other) === '[0,0]', told(other));
});

await session('a browser that does not tell its pictures', async () => {
    const page = await login('pwuser');
    await page.addInitScript(() => { delete HTMLVideoElement.prototype.requestVideoFrameCallback; });
    await openClip(page, 'Untold');
    step('it says how the video is shown', await byServerNote(page).count() === 1);
    const wrong = await apart(page, [0, 7, 19, 3]);
    step('each frame has its own picture', wrong.length === 0, told(wrong));
});

await session('played where the time in hand is not told', async () => {
    const page = await login('pwuser');
    // As in Safari; Firefox says seconds as microseconds. Both can go to the nearest keyframe.
    await page.addInitScript(() => {
        const Real = window.VideoFrame;
        window.VideoFrame = function (video) { return new Real(video, { timestamp: 0 }); };
        HTMLMediaElement.prototype.fastSeek = function (time) { this.currentTime = time; };
    });
    await openClip(page, 'Untimed');
    await goToFrame(page, 5);
    await page.locator('#play-pause').click();
    const seen = [];
    await eventually(async () => { seen.push((await shownFrame(page)).index); return seen.at(-1); }, (index) => index > 15);
    step('it plays on from the frame it was at', Math.min(...seen) >= 5 && seen.at(-1) > 15, told(seen));
});

await session('a jump that never ends', async () => {
    const page = await login('pwuser');
    await slowJumps(page);
    await openClip(page, 'Endless');
    await page.evaluate(() => { window.slow = [Infinity]; });
    await goToFrame(page, 8);
    const seen = await eventually(() => shownFrame(page), ({ pictured }) => pictured === 8);
    step('the server has the picture', isAt(seen, 8), told(seen));
    await page.evaluate(() => { window.slow = Array(20).fill(Infinity); });
    const since = Date.now();
    const wrong = await apart(page, [9, 10, 11, 3]);
    step('and at once those gone to after it', wrong.length === 0 && Date.now() - since < 4000 && await byServerNote(page).count() === 1, told([wrong, Date.now() - since]));
});

await session('a video that does not load again after an error', async () => {
    const page = await login('pwuser');
    await page.route(/never-answers/, () => undefined);
    await page.addInitScript(() => {
        const { load } = HTMLMediaElement.prototype;
        HTMLMediaElement.prototype.load = function () {
            if (window.isStalled && this.className === 'vv-source' && this.getAttribute('src')) this.src = '/never-answers.mp4';
            else load.call(this);
        };
    });
    const { name, id } = await openClip(page, 'Stalled', {}, 'damaged.mp4');
    for (const frame of upTo(20).slice(12)) refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/${frame}/picture`);
    await goToFrame(page, 15);
    await page.evaluate(() => { window.isStalled = true; });
    await page.fill('#frame-input', '25');
    await page.press('#frame-input', 'Enter');
    const seen = await eventually(() => shownFrame(page), ({ pictured }) => pictured === 25);
    step('the server has the picture', isAt(seen, 25), told([seen, await waitingNote(page).allInnerTexts()]));
    step('and all others from then on', (await apart(page, [30, 2])).length === 0 && await byServerNote(page).count() === 1);
    forgive(/decode|media/i);
});

await session('a part of the file that is not here yet', async () => {
    const page = await login('pwuser');
    const asked = countAsked(page);
    await slowJumps(page);
    await openClip(page, 'Far');
    await page.evaluate(() => {
        const { get } = Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype, 'buffered');
        Object.defineProperty(HTMLMediaElement.prototype, 'buffered', { configurable: true, get() { return this.isLate ? { length: 0 } : get.call(this); } });
        window.slow = [Infinity];
    });
    // Not settled: the browser is still on its way.
    await page.fill('#frame-input', '8');
    await page.press('#frame-input', 'Enter');
    const seen = await eventually(() => shownFrame(page), ({ pictured }) => pictured === 8);
    step('the server has the picture', isAt(seen, 8) && asked.count === 1, told([seen, asked]));
    await page.evaluate(() => { document.querySelector('.vv-source').isLate = false; });
    const wrong = await apart(page, [9, 3]);
    step('and the browser those of others', wrong.length === 0 && asked.count === 1 && await byServerNote(page).count() === 0, told([wrong, asked]));
});

await session('a picture that comes once its frame was left', async () => {
    const page = await login('pwuser');
    await slowJumps(page);
    await openClip(page, 'Returned');
    await goToFrame(page, 5);
    await page.evaluate(() => { window.slow = [1000, 1000]; });
    for (const index of [8, 5]) {
        await page.fill('#frame-input', String(index));
        await page.press('#frame-input', 'Enter');
    }
    const seen = [];
    await eventually(async () => {
        seen.push(await shownFrame(page));
        return page.evaluate(() => window.slow.length === 0 && !document.querySelector('.vv-source').seeking);
    }, Boolean);
    step('it is not shown over that in hand', seen.every((one) => isAt(one, 5)), told(seen.find((one) => !isAt(one, 5))));
});

await session('a jump that ends late', async () => {
    const page = await login('pwuser');
    await slowJumps(page);
    await openClip(page, 'Tardy');
    await press(page, '1', 'r');
    // Longer than a jump is waited for.
    await page.evaluate(() => { window.slow = [5500, 5500]; });
    // Neither is waited for: a video that is still on its way is no settled page.
    for (const index of [8, 14]) {
        await page.fill('#frame-input', String(index));
        await page.press('#frame-input', 'Enter');
    }
    const there = await eventually(() => shownFrame(page), ({ pictured }) => pictured === 14);
    step('the frame gone to meanwhile is shown', isAt(there, 14), told(there));
    await drag(page, [200, 20], [240, 50]);
    // The first one ends in this time.
    const seen = [];
    await eventually(async () => seen.push(await shownFrame(page)), (count) => count > 60);
    const now = seen.find((one) => !isAt(one, 14));
    await page.mouse.up();
    step('and stays under the box that is being drawn', !now && (await state(page)).boxes.length === 1, told([now, await state(page)]));
});

await session('pixels that are not square', async () => {
    const page = await login('pwuser');
    await openClip(page, 'Wide', {}, 'wide-pixels.mp4');
    const wrong = await apart(page, [0, 7, 19]);
    step('the picture has the size that the server knows', wrong.length === 0, told(wrong));
});

await finish();
