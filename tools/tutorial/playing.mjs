/** What the chapters do in the video editor. */
import { until } from './stage.mjs';

export async function openVideo(s, project) {
    await s.open(`/annotation/${project}`, '#video-canvas');
    await s.page.waitForFunction(() => document.getElementById('loading-overlay').hidden && document.getElementById('frame-total').textContent !== '0');
}

export async function goTo(s, frame) {
    await s.type('#frame-input', String(frame), { delay: 90 });
    await s.page.keyboard.press('Enter');
    await onFrame(s, frame);
}

/** The frame is on screen, with what is annotated on it. */
export async function onFrame(s, frame) {
    await s.page.waitForFunction(async (wanted) => {
        const { editor } = await import('/dev/js/video.js');
        return editor.index === wanted && document.getElementById('loading-overlay').hidden;
    }, frame);
    await s.hold(500);
}

/** Drag a box over `[x, y, width, height]` of the video. */
export async function boxOn(s, [x, y, width, height]) {
    const [from, to] = await s.page.evaluate(async (corners) => {
        const { editor } = await import('/dev/js/video.js');
        const { left, top } = editor.canvas.getBoundingClientRect();
        const { x: across, y: down, zoom } = editor.viewport;
        return corners.map(([atX, atY]) => ({ x: left + across + atX * zoom, y: top + down + atY * zoom }));
    }, [[x, y], [x + width, y + height]]);
    await s.drag(from, to);
    await s.hold(500);
}

/** The names of the tracks on the timeline. */
const tracks = (s) => s.page.locator('#track-names button').evaluateAll((all) => all.map((one) => one.getAttribute('aria-label').replace(/, .*/, '')).toSorted());

/** Run one of the ways to fill the frames between, and wait for its suggestions. */
export async function track(s, method, words) {
    await s.click(s.button('Track'), { settle: 700 });
    await s.click(s.dialog().getByRole('radio', { name: method }), { settle: 700 });
    await s.say(words);
    await s.click(s.button('Run', s.dialog()), { settle: 300 });
    await s.takes('the frames between are filled', async () => !await s.page.locator('#tracker-modal').isVisible());
}

/** Choose what to do with a whole track, in the menu of its name. */
export async function withTrack(s, name, action) {
    await s.click(s.button(new RegExp(`^${name}`), '#track-names'), { settle: 500 });
    await s.click(s.item(action), { settle: 500 });
}

export const tracksAre = (s, ...names) => until(`the tracks are ${names.join(', ')}`, async () => String(await tracks(s)) === String(names));
