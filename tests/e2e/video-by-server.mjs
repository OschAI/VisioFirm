/**
 * A video that the browser cannot play, shown by the server's pictures: going
 * through it, playing it, a server that is late or fails, and another video
 * after it. And one that it can play, whose file did not come at once.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, finish, login, openVideo, press, problems, refused, session, step } from './keyboard-lib.mjs';
import { PICTURE, apart, byServerNote, drawBox, goToFrame, openClip, shownFrame, state, videoProject, waitingNote } from './video-lib.mjs';
import { eventually, hold, launch, nothingFor, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into. The headless shell has no HEVC.

const page = await login('pwuser');
const told = JSON.stringify;
const isAt = (seen, index) => seen.index === index && seen.pictured === index;
const pressed = () => page.locator('#play-pause').getAttribute('aria-pressed');
const forgive = (pattern) => problems.splice(0, problems.length, ...problems.filter((text) => !pattern.test(text)));
const go = async (index, on = page) => {
    await on.fill('#frame-input', String(index));
    await on.press('#frame-input', 'Enter');
    await on.evaluate(() => document.activeElement.blur());
};
let asked = 0;
page.on('request', (request) => { if (PICTURE.test(request.url())) asked++; });

await session('playing while a picture loads', async () => {
    await openClip(page, 'Loading', {}, 'open-groups.mp4');
    for (const from of [5, 29]) {
        const late = await hold(page, PICTURE);
        await go(from);
        await late.asked;
        await press(page, 'Space');
        const given = late.release();
        const seen = await eventually(() => shownFrame(page), ({ index, pictured }) => index === pictured && index !== from && index > 0);
        step(`from ${from} it plays`, seen.index === seen.pictured && await pressed() === 'true', told([seen, await waitingNote(page).allInnerTexts()]));
        await press(page, 'Space');
        await given;
        const stopped = await goToFrame(page, 12);
        step('and other frames can be gone to', isAt(stopped, 12) && await waitingNote(page).count() === 0, told(stopped));
    }
});

await session('played by the server', async () => {
    await openClip(page, 'Played', {}, 'open-groups.mp4');
    await goToFrame(page, 20);
    const since = Date.now();
    await press(page, 'Space');
    const playing = [];
    await eventually(async () => {
        playing.push(await shownFrame(page));
        return playing.at(-1).pictured;
    }, (pictured) => pictured === 29);
    const took = Date.now() - since;
    step('no frame is left out', [21, 22, 23, 24, 25, 26, 27, 28].filter((index) => !playing.some(({ pictured }) => pictured === index)).length <= 1, told(playing));
    step('each is seen for its time', took > 800, `${took} ms`);
    step('it stops on the last', await eventually(pressed, (is) => is === 'false') === 'false' && isAt(await shownFrame(page), 29), told(await shownFrame(page)));
    await press(page, 'Space');
    const again = await eventually(() => shownFrame(page), ({ index, pictured }) => pictured > 0 && index === pictured && index < 20);
    step('and plays again from the first', again.index === again.pictured && again.index < 20, told(again));
    await press(page, 'Space', '1', 'r');
    await settled(page);
    step('stopped, it is drawn on', await drawBox(page) === 1, told(await state(page)));
    await press(page, 'Control+s');
    await settled(page);
});

await session('a range played over and over', async () => {
    await openClip(page, 'Range', {}, 'open-groups.mp4');
    await goToFrame(page, 8);
    await press(page, 'i', 'o');
    await page.click('#loop-btn');
    await page.evaluate(() => document.activeElement.blur());
    const before = asked;
    await press(page, 'Space');
    await nothingFor(1500);
    step('one frame is asked for no more', asked - before <= 1 && isAt(await shownFrame(page), 8), told([asked - before, await shownFrame(page)]));
    await press(page, 'Space');
    await goToFrame(page, 10);
    await press(page, 'o', 'Space');
    const seen = new Set();
    const since = asked;
    await eventually(async () => seen.add((await shownFrame(page)).pictured), () => seen.size === 3);
    await nothingFor(1500);
    step('three are, each for its time', [...seen].sort().join() === '10,8,9' && asked - since < 30, told([[...seen], asked - since]));
    await press(page, 'Space');
    await page.click('#loop-btn');
});

await session('a server that fails while it plays', async () => {
    await openClip(page, 'Fails', {}, 'open-groups.mp4');
    await page.route(PICTURE, (route) => route.fulfill({ status: 503, json: { error: 'storage_unavailable', detail: 'The media storage does not answer' } }));
    await goToFrame(page, 0);
    await press(page, 'Space');
    const note = page.locator('.vf-note', { hasText: 'Could not play on' });
    step('it says why it stopped', await eventually(() => note.count()) === 1 && /storage does not answer/.test(await note.innerText()), told(await page.locator('.vf-note').allInnerTexts()));
    step('and calls nothing damaged', await page.locator('.vf-note', { hasText: 'damaged' }).count() === 0 && await pressed() === 'false' && isAt(await shownFrame(page), 0), told(await shownFrame(page)));
    await page.unroute(PICTURE);
    const wrong = await apart(page, [7, 8]);
    step('it goes on once the server does', wrong.length === 0, told(wrong));
    forgive(/503/);
});

await session('a range before a keyframe that the browser shows instead', async () => {
    const whole = await launch({ channel: 'chromium' });
    const there = await login('pwuser', whole);
    await openClip(there, 'Before', {}, 'open-groups.mp4');
    await goToFrame(there, 7);
    await press(there, 'i');
    await goToFrame(there, 9);
    await press(there, 'o');
    await there.click('#loop-btn');
    await there.evaluate(() => document.activeElement.blur());
    await press(there, 'Space');
    const seen = new Set();
    await eventually(async () => seen.add((await shownFrame(there)).pictured), () => seen.size === 3);
    step('it is played', [...seen].sort().join() === '7,8,9', told([...seen]));
    await press(there, 'Space');
    const wrong = await apart(there, [8, 12, 3]);
    step('and other frames can be gone to', wrong.length === 0, told(wrong));
    await whole.close();
});

await session('pictures that are not shown', async () => {
    await page.addInitScript(() => {
        window.open = { made: 0, closed: 0 };
        const { createImageBitmap: make, ImageBitmap: { prototype } } = window;
        window.createImageBitmap = async (...all) => {
            const image = await make(...all);
            window.open.made++;
            return image;
        };
        const { close } = prototype;
        prototype.close = function () {
            window.open.closed++;
            close.call(this);
        };
    });
    await openClip(page, 'Closed', {}, 'open-groups.mp4');
    await press(page, 'Space');
    await eventually(() => shownFrame(page), ({ pictured }) => pictured > 5);
    await press(page, ...Array(8).fill('ArrowRight'), 'Space', ...Array(8).fill('ArrowLeft'), 'Space', 'Space');
    await settled(page);
    const { made, closed } = await page.evaluate(() => window.open);
    step('hold no memory', made > 10 && made === closed, `${made} made, ${closed} closed`);
});

await session('a frame that is left before its picture comes', async () => {
    // This one plays HEVC where the system does, and has the server's picture for the frames 7 to 9 alone.
    const whole = await launch({ channel: 'chromium' });
    const there = await login('pwuser', whole);
    await there.addInitScript(() => {
        const make = window.createImageBitmap;
        window.decoded = 0;
        window.createImageBitmap = async (...all) => {
            const image = await make(...all);
            await window.mayGoOn;
            window.decoded++;
            return image;
        };
    });
    await openClip(there, 'Left', {}, 'open-groups.mp4');
    if (await byServerNote(there).count()) {
        console.log('        it does not play HEVC: all pictures are the server\'s, and come one after the other');
        await whole.close();
        return;
    }
    const before = await there.evaluate(() => {
        window.mayGoOn = new Promise((next) => { window.goOn = next; });
        return window.decoded;
    });
    const answered = there.waitForResponse(PICTURE);
    await go(8, there);
    await (await answered).finished();
    const late = await hold(there, PICTURE);
    await go(9, there);
    await late.asked;
    await there.evaluate(() => window.goOn());
    await eventually(() => there.evaluate(() => window.decoded), (count) => count > before);
    const said = await eventually(() => waitingNote(there).allInnerTexts(), (texts) => texts.length > 0);
    step('it is not shown for the next one', told(said) === '["Loading frame 9…"]' && (await shownFrame(there)).pictured === 0, told([said, await shownFrame(there)]));
    await late.release();
    await settled(there);
    step('which is waited for', isAt(await shownFrame(there), 9), told(await shownFrame(there)));
    await whole.close();
});

await session('another video opened before it is known that the server has the first', async () => {
    const { name, id } = await videoProject(page, 'Both', {}, 'clip.mp4', 'no-beginning.mp4');
    refused.add(`GET /api/v1/projects/${name}/videos/${id}/frames/0/picture`);
    refused.add(`GET /api/v1/projects/${name}/videos/${id + 1}/frames/0/picture`);
    await openVideo(page, name);
    const late = await hold(page, PICTURE);
    await page.locator('.video-item', { hasText: 'no-beginning' }).click();
    await late.asked;
    await page.locator('.video-item', { hasText: 'clip' }).click();
    await eventually(() => page.locator('#loading-overlay').isHidden());
    await late.release();
    await settled(page);
    const before = asked;
    const wrong = await apart(page, [3, 12]);
    step('the browser shows the other', wrong.length === 0 && asked === before && await byServerNote(page).count() === 0, told([wrong, asked - before]));
    forgive(/ 400 |media|decode/i);
});

await session('another video after it', async () => {
    const { name } = await videoProject(page, 'Two', {}, 'open-groups.mp4', 'never-there.mp4', 'groups-beginning.mp4');
    const item = (file) => page.locator('.video-item', { hasText: file });
    // What the first one asks for before it opens comes only once the second is open.
    const late = await hold(page, PICTURE, { times: 2 });
    await page.goto(`${BASE}/annotation/${name}`, { waitUntil: 'commit' });
    await item('open-groups').click();
    await late.asked;
    await item('groups-beginning').click();
    await eventually(() => page.locator('#loading-overlay').isHidden());
    await late.release();
    const wrong = await apart(page, [13, 20, 29]);
    step('a late answer for the first changes nothing', wrong.length === 0, told(wrong));
    await item('never-there').click();
    await eventually(() => page.locator('#loading-overlay').isHidden());
    await settled(page);
    const before = asked;
    const own = await apart(page, [0, 5, 12]);
    step('and one that the browser plays is its own again', own.length === 0 && asked === before, told([own, asked - before]));
    forgive(/ 400 /);
});

await session('a file that does not come at once', async () => {
    const { name } = await videoProject(page, 'Once');
    const before = asked;
    const FILE = /\/videos\/[^?]*clip\.mp4/;
    // That of the picture in the list, and the page's own.
    let left = 2;
    await page.route(FILE, (route) => (left-- > 0 ? route.abort('failed') : route.continue()));
    await openVideo(page, name);
    const wrong = await apart(page, [3, 12]);
    step('one failed request is made again', wrong.length === 0 && asked === before && await byServerNote(page).count() === 0, told([wrong, asked - before]));
    await page.unroute(FILE);

    await page.route(FILE, (route) => route.abort('failed'));
    await page.goto('about:blank');
    await page.goto(`${BASE}/annotation/${name}`);
    const over = page.locator('#loading-overlay');
    step('one that does not come is no fault of the browser', await eventually(async () => /Could not load the video/.test(await over.innerText())) && await byServerNote(page).count() === 0, await over.innerText());
    await page.unroute(FILE);
    await over.getByRole('button', { name: 'Retry' }).click();
    await eventually(() => over.isHidden());
    await settled(page);
    step('Retry opens it', isAt(await shownFrame(page), 0) && asked === before, told([await shownFrame(page), asked - before]));
    forgive(/ERR_FAILED|media|Could not/i);
});

await finish();
