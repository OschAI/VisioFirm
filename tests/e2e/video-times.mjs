/**
 * The picture under a box is the one the server has of its frame, by its
 * pixels: where the rate varies, in a video that came in before the times of
 * its pictures were stored, at a constant one, in a file that starts above
 * zero, and where a picture is shown for long before a keyframe: Chromium
 * shows the next one well before its time then.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, call, finish, login, openVideo, press, session, step } from './keyboard-lib.mjs';
import { shownFrame, videoProject, watchBoxes } from './video-lib.mjs';
import { eventually, settled } from './waits.mjs';

const page = await login('pwuser');
await page.addInitScript(() => {
    // As a browser that lands on keyframes when it is asked to be fast, for the session that wants one.
    if (sessionStorage.landsNear) {
        HTMLMediaElement.prototype.fastSeek = function (time) { this.currentTime = Math.floor(time * 2) / 2 + 0.01; };
    }
    const real = HTMLVideoElement.prototype.requestVideoFrameCallback;
    HTMLVideoElement.prototype.requestVideoFrameCallback = function (told) {
        return real.call(this, (now, about) => {
            if (window.untold) this.requestVideoFrameCallback(told);
            else {
                // A page that is busy hears of a picture when the video shows the next one.
                for (const until = performance.now() + (window.busyFor ?? 0); performance.now() < until;);
                told(now, about);
            }
        });
    };
});

/** The number that the server's picture of each frame shows. */
const picturesOf = ({ name, id }, count) => page.evaluate(async ([project, video, frames]) => {
    const context = Object.assign(document.createElement('canvas'), { width: 320, height: 240 }).getContext('2d');
    const numbers = [];
    for (let frame = 0; frame < frames; frame++) {
        const image = await createImageBitmap(await (await fetch(`/dev/picture/${project}/${video}/${frame}`)).blob());
        context.drawImage(image, 0, 0);
        const { data } = context.getImageData(0, 110, 320, 1);
        let left = 0;
        while (left < 320 && !(data[left * 4] > 150 && data[left * 4 + 1] < 100 && data[left * 4 + 2] < 100)) left++;
        numbers.push(Math.round((left - 40) / 5));
    }
    return numbers;
}, [name, id, count]);

/** On each frame a box where the server's picture has its square. */
async function boxed(project) {
    const frames = await call(page, 'GET', `/projects/${project.name}/videos/${project.id}/frames`);
    const pictures = await picturesOf(project, frames.length);
    for (const [n, picture] of pictures.entries()) {
        await call(page, 'PUT', `/projects/${project.name}/videos/${project.id}/frames/${n}/annotations`,
            { annotations: [{ type: 'rect', label: 'box', bbox: [40 + 5 * picture, 165, 100, 60] }], draft: true });
    }
    return { frames, pictures };
}

const timeline = async (part) => {
    const at = await page.locator('#timeline-canvas').boundingBox();
    return [at.x + 104 + (at.width - 104) * part, at.y + 10];
};
async function scrub() {
    await page.mouse.move(...await timeline(0.02));
    await page.mouse.down();
    for (let i = 0; i < 40; i++) await page.mouse.move(...await timeline(0.02 + i / 42));
    for (let i = 40; i > 0; i--) await page.mouse.move(...await timeline(0.02 + i / 42));
    await page.mouse.up();
    await settled(page);
}
const told = (value) => JSON.stringify(value);

/** Every way to a frame. A picture that no frame has is shown while playing all the same, with the frame that comes next. */
async function everyWay(project, { frames, pictures }) {
    await openVideo(page, project.name);
    const watch = await watchBoxes(page);
    const apart = async (what, playing = false) => {
        const { samples, apart: list } = await watch.seen();
        const wrong = list.filter((each) => pictures.includes(Math.round((Number(each.split('/')[0]) - 40) / 5)));
        // Firefox tells of some pictures a moment before the video has them: the box is there first, for up to three refreshes.
        const early = playing && process.env.VF_BROWSER === 'firefox' ? samples / 5 : 0;
        step(what, samples > 10 && wrong.length <= early, `${wrong.length} of ${samples}: ${wrong.slice(0, 8).join(' ')}`);
    };
    await press(page, 'Home');
    const seen = [];
    const clocks = [];
    for (let n = 0; n < frames.length; n++) {
        const { pictured } = await eventually(() => shownFrame(page), (now) => now.index === n && now.pictured === pictures[n]);
        seen.push(pictured);
        clocks.push((await page.locator('#current-time').textContent()).split(' ')[0]);
        await press(page, 'ArrowRight');
    }
    step('each frame shows the picture the server has of it', told(seen) === told(pictures), `${told(seen)}, not ${told(pictures)}`);
    const times = frames.map(({ timestamp }) => `00:${timestamp.toFixed(2).padStart(5, '0')}`);
    step('and the clock when it is shown', told(clocks) === told(times), `${told(clocks)}, not ${told(times)}`);
    await apart('stepping: no box on another picture');
    await scrub();
    await apart('scrubbing');
    for (const rate of ['1', '2']) {
        await page.selectOption('#playback-rate', rate);
        await press(page, 'Home');
        await settled(page);
        await page.click('#play-pause');
        await page.waitForFunction(async () => (await import('/dev/js/video.js')).editor.index >= 12);
        await page.click('#play-pause');
        await settled(page);
        await apart(`playing at ${rate}`, true);
        const at = await eventually(() => shownFrame(page), (now) => now.pictured === pictures[now.index]);
        step('and stopped, the frame in hand is the one seen', at.pictured === pictures[at.index], told(at));
    }
    await watch.end();
}

await session('a rate that varies', async () => {
    const project = await videoProject(page, 'Varies', {}, 'varying.mp4');
    const about = await boxed(project);
    step('its frames are its pictures', about.pictures.every((picture, n) => picture === n), told(about.pictures));
    await everyWay(project, about);
});

await session('playing on a busy page', async () => {
    const project = await videoProject(page, 'Busy', {}, 'varying.mp4');
    const { pictures } = await boxed(project);
    await openVideo(page, project.name);
    const watch = await watchBoxes(page);
    await page.evaluate(() => { window.busyFor = 60; });
    await press(page, 'Home');
    await settled(page);
    await watch.seen();
    await page.click('#play-pause');
    await page.waitForFunction(async () => (await import('/dev/js/video.js')).editor.index >= 20);
    await page.click('#play-pause');
    await settled(page);
    const { samples, apart } = await watch.seen();
    step('each box is on its own picture', samples > 10 && apart.length === 0, `${apart.length} of ${samples}: ${apart.slice(0, 8).join(' ')}`);
    const at = await eventually(() => shownFrame(page), (now) => now.pictured === pictures[now.index]);
    step('and the frame in hand is the one seen', at.pictured === pictures[at.index], told(at));
    await watch.end();
});

await session('a video of before', async () => {
    const project = await videoProject(page, 'Before', {}, 'varying.mp4');
    await page.request.post(`${BASE}/dev/video-of-before/${project.id}`);
    const about = await boxed(project);
    step('its frames are not its pictures', new Set(about.pictures).size < about.pictures.length, told(about.pictures));
    await everyWay(project, about);
});

for (const file of ['pauses.mp4', 'pauses.mov', 'pauses.mkv']) {
    for (const before of [false, true]) {
        await session(`${file}${before ? ' of before' : ''}`, async () => {
            const project = await videoProject(page, 'Pauses', {}, file);
            if (before) await page.request.post(`${BASE}/dev/video-of-before/${project.id}`);
            await everyWay(project, await boxed(project));
        });
    }
}

await session('a constant rate', async () => {
    const project = await videoProject(page, 'Constant');
    await everyWay(project, await boxed(project));
});

await session('a file that starts above zero', async () => {
    const project = await videoProject(page, 'Shifted', {}, 'shifted.mp4');
    await everyWay(project, await boxed(project));
    // Its end, by each way there is; over and over as well, where the element would begin again.
    await page.click('#loop-btn');
    for (const [key, pictured] of [['Home', 0], ['End', 19], ['ArrowLeft', 18], ['ArrowRight', 19], ['Home', 0], ['End', 19]]) {
        await press(page, key);
        const now = await eventually(() => shownFrame(page), (at) => at.index === pictured && at.pictured === pictured);
        step(`${key}: its picture ${pictured}`, now.index === pictured && now.pictured === pictured, told(now));
    }
});

await session('scrubbed, the presented pictures not told', async () => {
    // A page that is busy hears of a picture long after it can be drawn: what a seek showed is right by itself.
    const project = await videoProject(page, 'Untold');
    await boxed(project);
    for (const landsNear of [false, true]) {
        await page.evaluate((on) => { sessionStorage.landsNear = on ? '1' : ''; }, landsNear);
        await openVideo(page, project.name);
        const watch = await watchBoxes(page);
        await page.evaluate(() => { window.untold = true; });
        await scrub();
        const { samples, apart } = await watch.seen();
        step(`no box on another picture${landsNear ? ', where a fast seek lands beside its frame' : ''}`, samples > 10 && apart.length === 0,
            `${apart.length} of ${samples}: ${apart.slice(0, 8).join(' ')}`);
        await watch.end();
    }
});

await finish();
