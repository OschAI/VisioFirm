/** What the suites of the video editor share: a project from a clip, places on its picture, and what the page draws. */
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { call, openVideo, RUN } from './keyboard-lib.mjs';
import { eventually, settled } from './waits.mjs';

/**
 * A project of one clip of this folder. clip.mp4 has B-frames, and so begins
 * a frame or two in; clip.mkv keeps its times in whole milliseconds. Both have
 * 20 frames of 320x240, a red square at x = 40 + 5n, y 60..160, on frame n.
 * late.mp4 has 20 of them, the first one only at 0.2 seconds.
 * varying.mp4 has 20 too, each shown for another time than the next.
 * shifted.mp4 has 20, the first one at 2.5 seconds.
 * pauses.mp4, .mov and .mkv have 20 with B-frames, the 7th and the 14th shown
 * for 1.5 seconds and a keyframe after each; the last two begin above zero.
 * damaged.mp4 has 40 such frames, a keyframe every ten, and a hole in the
 * file from frame 12 on: a browser shows none of the frames 7 to 19, and the
 * server none from 12 on.
 * open-groups.mp4 is HEVC of x265 with open groups, 30 frames, a keyframe
 * every ten: Chromium shows 10 and 20 for the three before each when it goes there.
 * never-there.mp4 is H.264 of x264 with open groups, 30 too: a jump behind its
 * second keyframe never ends in Chromium.
 * no-beginning.mp4 has 20, a keyframe every five, the first one damaged:
 * Chromium does not open it, and the frames 0 to 4 have no picture.
 * groups-beginning.mp4 is open-groups.mp4 with its first keyframe damaged:
 * Chromium with HEVC opens it, and shows 10 first.
 * wide-pixels.mp4 is clip.mp4 with pixels twice as wide as high: a browser
 * makes it 640 wide.
 * damaged-start.mp4 has 40 too, of which the first are damaged: Chromium opens
 * none of it, so only tests/test_damaged_beginnings.py has it.
 */
export async function videoProject(page, name, body = {}, ...files) {
    const clips = (files.length ? files : ['clip.mp4']).map((file) => {
        const data = readFileSync(new URL(file, import.meta.url));
        return [data.toString('base64'), file, createHash('md5').update(data).digest('hex')];
    });
    const upload = await page.evaluate(async (all) => {
        const { upload_id } = await (await fetch('/api/v1/uploads', { method: 'POST' })).json();
        const send = async (method, path, fields) => {
            const form = new FormData();
            for (const [key, value] of Object.entries(fields)) form.append(key, value);
            const answer = await fetch(`/api/v1/uploads/${upload_id}/${path}`, { method, body: form });
            if (!answer.ok) throw new Error(`${path}: ${await answer.text()}`);
        };
        for (const [i, [base64, filename, checksum]] of all.entries()) {
            const clip = new Blob([Uint8Array.from(atob(base64), (char) => char.charCodeAt(0))]);
            await send('PUT', 'chunks', { file_id: `v${i}`, chunk_index: '0', chunk: clip });
            await send('POST', 'files', { file_id: `v${i}`, filename, total_chunks: '1', checksum });
        }
        return upload_id;
    }, clips);
    const made = await call(page, 'POST', '/projects', {
        name: `${name}${RUN}`, upload_id: upload, target_fps: 5, setup_type: 'Video Detection', classes: ['box', 'van'], ...body,
    });
    if (!made.name) throw new Error(`${name}: ${JSON.stringify(made)}`);
    const [{ id }] = await eventually(() => call(page, 'GET', `/projects/${made.name}/videos`), (videos) => videos.length === clips.length);
    return { name: made.name, id };
}

/** The same, open; its page and a few ways to look at it. */
export async function openClip(page, ...about) {
    const project = await videoProject(page, ...about);
    await openVideo(page, project.name);
    return project;
}

/** A point of the picture, on the page. */
export const onPicture = (page, x, y) => page.evaluate(async ([px, py]) => {
    const { canvas, viewport } = (await import('/dev/js/video.js')).editor;
    const { left, top } = canvas.getBoundingClientRect();
    return [left + viewport.x + px * viewport.zoom, top + viewport.y + py * viewport.zoom];
}, [x, y]);

/** Go to a frame by its number; what is shown then. */
export async function goToFrame(page, index) {
    await page.fill('#frame-input', String(index));
    await page.press('#frame-input', 'Enter');
    await page.evaluate(() => document.activeElement.blur());
    await settled(page);
    return shownFrame(page);
}

/** How many boxes there are once one was drawn, or was not let. */
export async function drawBox(page) {
    await drag(page, [200, 20], [240, 50]);
    await page.mouse.up();
    return (await state(page)).boxes.length;
}

/** Of the frames gone to, those that do not show their own picture. */
export async function apart(page, frames) {
    const wrong = [];
    for (const index of frames) {
        const seen = await goToFrame(page, index);
        if (seen.index !== index || seen.pictured !== index) wrong.push(seen);
    }
    return wrong;
}

/** The address under which the server has a frame's picture. */
export const PICTURE = /\/frames\/\d+\/picture$/;
/** What is said while a picture is waited for, or does not come. */
export const waitingNote = (page) => page.locator('.vv-waiting:not([hidden])');
export const byServerNote = (page) => page.locator('.vf-note', { hasText: 'This browser cannot show all of' });

/** Press at one point of the picture and move to others, the button still held. */
export async function drag(page, from, ...to) {
    await page.mouse.move(...await onPicture(page, ...from));
    await page.mouse.down();
    for (const at of to) await page.mouse.move(...await onPicture(page, ...at), { steps: 4 });
}

/** What the editor holds. */
export const state = (page) => page.evaluate(async () => {
    const { editor } = await import('/dev/js/video.js');
    return {
        id: editor.id, index: editor.index, unsaved: editor.unsaved, drawing: editor.draft !== null, selected: editor.annotations.indexOf(editor.selected),
        boxes: editor.annotations.map(({ x, y, width, height }) => [x, y, width, height].map(Math.round).join()),
        proposed: editor.annotations.map(({ isPreannotation }) => isPreannotation),
    };
});

/** Which frame the picture on the canvas is of, by where its red square is, and which the editor has in hand. */
export const shownFrame = (page) => page.evaluate(async () => {
    const { canvas, viewport: { x, y, zoom }, index } = (await import('/dev/js/video.js')).editor;
    const { data } = canvas.getContext('2d').getImageData(0, Math.round(y + 110 * zoom), canvas.width, 1);
    let left = 0;
    while (left < canvas.width && !(data[left * 4] > 150 && data[left * 4 + 1] < 100 && data[left * 4 + 2] < 100)) left++;
    return { index, pictured: Math.round(((left - x) / zoom - 40) / 5) };
});

/** Delete the object in hand, and say yes when it asks about the rest of its track. */
export async function deleteSelected(page) {
    await page.keyboard.press('Delete');
    await settled(page);
    const yes = page.locator('.vf-dialog button[class*="danger"]');
    if (await yes.isVisible()) await yes.click();
}

/** Choose what to delete in the range from its menu, by the id of the choice. */
export async function deleteInRange(page, choice) {
    await page.click('#delete-in-range > button');
    await page.click(choice);
}

/**
 * On every animation frame from now on, whether the boxes are those of the
 * picture under them: each is 40 + 5n wide of the left, y 165..225, where n is
 * the number its picture shows. `apart` has those that were not, as where the
 * square was and where the box was.
 */
export async function watchBoxes(page) {
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        const seen = window.seen = { samples: 0, apart: [], on: true };
        const edge = (y, is) => {
            const { viewport: { x, y: top, zoom }, canvas } = editor;
            const { data } = canvas.getContext('2d').getImageData(0, Math.round(top + y * zoom), canvas.width, 1);
            let left = Math.max(0, Math.ceil(x));
            while (left < canvas.width && !is(data[left * 4], data[left * 4 + 1], data[left * 4 + 2])) left++;
            return (left - x) / zoom;
        };
        const look = () => {
            // The square of the picture, and the box below it: whatever is not of the picture's grey.
            const square = edge(110, (r, g, b) => r > 150 && g < 100 && b < 100);
            const box = edge(215, (r, g, b) => Math.max(r, g, b) - Math.min(r, g, b) > 40);
            seen.samples++;
            if (Math.abs(square - box) > 3.5) seen.apart.push([Math.round(square), Math.round(box)].join('/'));
            if (seen.on) requestAnimationFrame(look);
        };
        requestAnimationFrame(look);
    });
    return {
        /** What there was since this was last asked, on more than ten frames. */
        seen: async () => {
            await eventually(() => page.evaluate(() => window.seen.samples), (count) => count > 10);
            return page.evaluate(() => {
                const now = { ...window.seen };
                Object.assign(window.seen, { samples: 0, apart: [] });
                return now;
            });
        },
        end: () => page.evaluate(() => { window.seen.on = false; }),
    };
}

/** Count, before the page opens, how often the canvas and the timeline are drawn, and what is waited for. */
export const countDrawings = (page) => page.addInitScript(() => {
    const did = window.did = { canvas: 0, timeline: 0, waited: 0, presented: 0, most: 0, calls: 0 };
    const now = { canvas: 0, timeline: 0 };
    const ask = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (run) => ask((at) => {
        did.waited++;
        run(at);
    });
    const each = () => {
        did.most = Math.max(did.most, now.canvas, now.timeline);
        now.canvas = now.timeline = 0;
        ask(each);
    };
    ask(each);
    const context = CanvasRenderingContext2D.prototype;
    const around = (name, before) => {
        const real = context[name];
        context[name] = function (...args) {
            before.call(this);
            return real.apply(this, args);
        };
    };
    // Each begins with an empty canvas.
    around('clearRect', function () {
        const which = this.canvas.id.replace('-canvas', '').replace('video', 'canvas');
        if (!(which in now)) return;
        did[which]++;
        now[which]++;
    });
    for (const name of ['fillRect', 'fillText', 'fill', 'stroke']) around(name, () => { did.calls++; });
    document.addEventListener('DOMContentLoaded', () => {
        const wait = setInterval(() => {
            const video = document.querySelector('.vv-source');
            if (!video) return;
            clearInterval(wait);
            const next = () => {
                if (!video.paused) did.presented++;
                video.requestVideoFrameCallback(next);
            };
            video.requestVideoFrameCallback(next);
        }, 20);
    });
});

/** What was drawn while `act` ran, and in the frames after it; `waited` leaves out those waited for here. */
export async function drawnBy(page, act) {
    const before = await page.evaluate(() => { window.did.most = 0; return { ...window.did }; });
    await act();
    return page.evaluate(async (then) => {
        for (let i = 0; i < 4; i++) await new Promise((next) => { requestAnimationFrame(next); });
        const { most, ...now } = window.did;
        const counts = Object.fromEntries(Object.entries(now).map(([key, value]) => [key, value - then[key]]));
        return { ...counts, waited: counts.waited - 4, most };
    }, before);
}
