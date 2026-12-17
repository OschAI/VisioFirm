/**
 * W5v in a real browser: persistent video tracks, per-track and per-frame
 * attributes with timeline lanes and boundary drag, video keypoints with
 * optical flow, ghost trail and solid/hollow joints, Make keyframe, and the
 * keypoint exports.
 *
 * Expects `tests/e2e/serve.py` running with its VideoTracks (Video Detection)
 * and VideoPose (Video Keypoints) projects. VF_SHOTS names a screenshot folder.
 */

import { chromium } from 'playwright';
import AxeBuilder from '@axe-core/playwright';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
const TRACKS = 'VideoTracks';
const POSE = 'VideoPose';

let passed = 0;
let failed = 0;
const pageErrors = [];
const consoleErrors = [];

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(64)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await chromium.launch();
const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
await page.addInitScript(() => {
    const draw = CanvasRenderingContext2D.prototype.drawImage;
    CanvasRenderingContext2D.prototype.drawImage = function (source, ...rest) {
        if (source instanceof HTMLVideoElement && source.seeking) return;
        return draw.call(this, source, ...rest);
    };
});
page.on('pageerror', (e) => pageErrors.push(e.message));
page.on('console', (msg) => {
    if (msg.type() === 'error' && !/status of 40[0-9]/.test(msg.text())) consoleErrors.push(msg.text());
});
page.on('dialog', (dialog) => {
    pageErrors.push(`native ${dialog.type()}: ${dialog.message()}`);
    void dialog.dismiss();
});
const snap = async (name) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };

async function axe(name, include) {
    let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
    if (include) builder = builder.include(include);
    const { violations } = await builder.analyze();
    const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    step(`axe: ${name}`, bad.length === 0,
         bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)
             .join('; ').slice(0, 600));
}

const api = (path, init) => page.evaluate(async ([p, i]) => {
    const response = await fetch(`/api/v1${p}`, i);
    const text = await response.text();
    let body = null;
    try { body = text ? JSON.parse(text) : null; } catch { body = text; }
    return { status: response.status, body };
}, [path, init]);
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const eventually = async (read, accept) => {
    let value = await read();
    for (let i = 0; i < 120 && !accept(value); i++) {
        await page.waitForTimeout(150);
        value = await read();
    }
    return value;
};

async function projectVideo(project) {
    return page.evaluate(async (p) => {
        const response = await fetch(`/api/v1/projects/${p}/videos`);
        const videos = await response.json();
        return videos[0]?.id;
    }, project);
}
async function resetProject(project) {
    const videoId = await projectVideo(project);
    await api(`/projects/${project}/annotations?video_id=${videoId}`, { method: 'DELETE' });
    return videoId;
}
async function annotations(project, videoId) {
    return (await api(`/projects/${project}/videos/${videoId}/annotations`)).body ?? {};
}
async function tracksOf(project, videoId) {
    return (await api(`/projects/${project}/videos/${videoId}/tracks`)).body ?? [];
}

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

const trackVideo = await resetProject(TRACKS);
const poseVideo = await resetProject(POSE);

/** Canvas coordinates (page pixels) of a video pixel. */
const screenAt = (x, y) => page.evaluate(async ([px, py]) => {
    const { globals } = await import('/static/js/video_globals.js');
    const rect = globals.canvas.getBoundingClientRect();
    return [rect.left + globals.viewport.x + px * globals.viewport.zoom,
            rect.top + globals.viewport.y + py * globals.viewport.zoom];
}, [x, y]);
const clickVideo = async (x, y) => {
    const [px, py] = await screenAt(x, y);
    await page.mouse.click(px, py);
};
const dragVideo = async (x1, y1, x2, y2) => {
    const [ax, ay] = await screenAt(x1, y1);
    const [bx, by] = await screenAt(x2, y2);
    await page.mouse.move(ax, ay);
    await page.mouse.down();
    await page.mouse.move(bx, by, { steps: 8 });
    await page.mouse.up();
};
async function openVideo(project) {
    await page.goto(`${BASE}/annotation/${project}`, { waitUntil: 'networkidle' });
    await page.locator('.video-item').first().click();
    await page.waitForFunction(() => {
        const c = document.querySelector('#video-canvas');
        return c instanceof HTMLCanvasElement && c.width > 0 && c.height > 0
            && document.querySelector('#loading-overlay')?.hidden
            && document.querySelector('#frame-total')?.textContent !== '0';
    }, null, { timeout: 25000 });
    await page.waitForTimeout(300);
}
async function goFrame(n) {
    await page.fill('#frame-input', String(n));
    await page.press('#frame-input', 'Enter');
    await page.waitForTimeout(250);
}
async function save() {
    await page.keyboard.press('Control+s');
    await page.waitForTimeout(500);
}
/** Start the tracker from the modal and wait for the job card to finish. */
async function runTracker(method) {
    const started = page.waitForResponse((r) => /\/videos\/\d+\/tracking$/.test(r.url()) && r.request().method() === 'POST');
    await page.click('#start-tracking');
    const job = await (await started).json();
    const note = page.locator(`.vf-tray .vf-note[data-job="${job.id}"]:not([data-running])`);
    await note.waitFor({ timeout: 120000 });
    const failed = await note.evaluate((el) => el.classList.contains('vf-note--error'));
    if (failed) throw new Error(`tracking failed: ${await note.locator('.vf-note__body').textContent()}`);
    await page.waitForTimeout(500);
}
async function panelText() {
    return page.locator('#video-object-panel').innerText().catch(() => '');
}
async function chooseOption(attr, value) {
    await page.locator(`#video-object-panel .ma-attr[data-attr="${attr}"] .vf-sel__btn`).click();
    await page.locator(`#video-object-panel .ma-attr[data-attr="${attr}"] .vf-sel__pop [role="option"]`, { hasText: value }).click();
    await page.waitForTimeout(400);
}

// ---------------------------------------------------------- video tracks
await openVideo(TRACKS);
step('the video workspace opens with the box tool', await page.locator('#rect-mode').isVisible());

// Draw a box on frame 0 and 10 around the moving red square: x = 40 + 5n, y 60..160.
await page.locator('.classes-bottom .class-tag[data-class="box"] .class-tag-label').click();
await page.click('#rect-mode');
await dragVideo(40, 60, 140, 160);
await goFrame(10);
await dragVideo(90, 60, 190, 160);
await goFrame(0);
await page.click('#select-mode');
await clickVideo(90, 110);
await page.waitForTimeout(500);
let text = (await panelText()).toLowerCase();
step('selecting a drawn box opens its track panel', text.includes('box') && text.includes('per track')
    && text.includes('per frame'), text.slice(0, 160).replace(/\n/g, ' | '));
await save();
let every = await annotations(TRACKS, trackVideo);
const frame0Track = every['0']?.annotations?.[0]?.track_id;
step('saving a drawn shape creates and keeps its persistent track', frame0Track != null,
    String(every['0']?.annotations?.[0]?.track_id));

// Select the frame 10 box so its own track is created, then interpolate between the two.
await goFrame(10);
await clickVideo(140, 110);
await page.waitForTimeout(400);
await save();
await goFrame(0);
await page.keyboard.press('i');
await goFrame(10);
await page.keyboard.press('o');
await page.keyboard.press('t');
await page.locator('#tracker-modal.is-open').waitFor();
step('the tracker dialog is open and offers interpolation', await page.locator('.method-option[data-method="interpolate"]').isVisible());
const trackerText = await page.locator('#tracker-modal').innerText();
step('the box tracker methods are shown', trackerText.includes('OpenCV') && trackerText.includes('SAM 2.1'),
    trackerText.replace(/\n/g, ' | ').slice(0, 150));
await page.click('.method-option[data-method="interpolate"]');
await runTracker('interpolate');
await save();
every = await annotations(TRACKS, trackVideo);
const ids = new Set();
for (let n = 0; n <= 10; n++) {
    for (const a of [...(every[String(n)]?.annotations ?? []), ...(every[String(n)]?.predictions ?? [])]) {
        if (a.track_id != null) ids.add(a.track_id);
    }
}
step('interpolated frames keep one shared track id', ids.size === 1 && !ids.has(null),
    JSON.stringify([...ids]));
const trackId = [...ids][0];
step('interpolated frames are predictions with the shared track', (every['5']?.predictions?.[0]?.track_id === trackId));

// Per-track attribute edit from the panel.
await goFrame(0);
await clickVideo(90, 110);
await page.waitForTimeout(500);
await page.locator('#video-object-panel .ma-attr[data-attr="role"] .vf-sel__btn').waitFor();
await chooseOption('role', 'Driver');
let tracks = await eventually(() => tracksOf(TRACKS, trackVideo),
    (list) => list.some((t) => t.id === trackId && t.attributes?.role === 'Driver'));
step('editing a per-track attribute updates the track', tracks.some((t) => t.id === trackId && t.attributes?.role === 'Driver'),
    JSON.stringify(tracks.map((t) => [t.id, t.attributes])));

// Per-frame attribute: Sitting from frame 0 until the next change (frame 10 is set next).
await chooseOption('activity', 'Sitting');
await eventually(() => annotations(TRACKS, trackVideo),
    (all) => all['0']?.annotations?.[0]?.attributes?.activity === 'Sitting'
        && all['5']?.predictions?.[0]?.attributes?.activity === 'Sitting');
every = await annotations(TRACKS, trackVideo);
step('a per-frame edit until the next change applies to the track', every['0']?.annotations?.[0]?.attributes?.activity === 'Sitting'
    && every['5']?.predictions?.[0]?.attributes?.activity === 'Sitting'
    && every['10']?.annotations?.[0]?.attributes?.activity === 'Sitting',
    JSON.stringify([every['0']?.annotations?.[0]?.attributes, every['10']?.annotations?.[0]?.attributes]));

await goFrame(10);
await clickVideo(140, 110);
await page.waitForTimeout(400);
await page.locator('#video-object-panel .vv-scope__btn[data-scope="end"]').click();
await chooseOption('activity', 'Standing');
every = await eventually(() => annotations(TRACKS, trackVideo),
    (all) => all['10']?.annotations?.[0]?.attributes?.activity === 'Standing');
step('a "to track end" edit changes only from that frame on', every['10']?.annotations?.[0]?.attributes?.activity === 'Standing'
    && every['9']?.predictions?.[0]?.attributes?.activity === 'Sitting',
    JSON.stringify([every['9']?.predictions?.[0]?.attributes, every['10']?.annotations?.[0]?.attributes]));
await snap('w5v-tracks-panel');

// Timeline attribute lanes and dragging a boundary from frame 10 to frame 6.
const lanes = await page.evaluate(async () => {
    const timeline = await import('/static/js/timeline_helpers.js');
    const { globals } = await import('/static/js/video_globals.js');
    const canvas = globals.tlCanvas;
    const rect = canvas.getBoundingClientRect();
    const fw = (canvas.clientWidth - 104) / globals.frames.length;
    const boundary = timeline.laneBoundaries().find((b) => b.key === 'activity');
    return {
        height: canvas.clientHeight,
        boundary,
        left: rect.left,
        top: rect.top,
        width: canvas.clientWidth,
        fw,
    };
});
step('the timeline draws an attribute lane below the track', lanes.boundary != null && lanes.height > 100,
    JSON.stringify({ height: lanes.height, boundary: lanes.boundary }));
if (lanes.boundary) {
    const y = lanes.top + lanes.boundary.y;
    const startX = lanes.left + lanes.boundary.x;
    const targetX = lanes.left + lanes.boundary.x
        + (6 - lanes.boundary.frameIndex + 0.5) * lanes.fw;
    await page.mouse.move(startX, y);
    await page.mouse.down();
    await page.mouse.move(targetX, y, { steps: 8 });
    await page.mouse.up();
    every = await eventually(() => annotations(TRACKS, trackVideo),
        (all) => all['6']?.predictions?.[0]?.attributes?.activity === 'Standing');
    step('dragging a lane boundary moves the change to the new frame',
        every['6']?.predictions?.[0]?.attributes?.activity === 'Standing'
        && every['5']?.predictions?.[0]?.attributes?.activity === 'Sitting',
        JSON.stringify([every['5']?.predictions?.[0]?.attributes, every['6']?.predictions?.[0]?.attributes]));
    const readMoved = () => page.evaluate(async () => {
        const timeline = await import('/static/js/timeline_helpers.js');
        return timeline.laneBoundaries().find((b) => b.key === 'activity')?.frameNumber;
    });
    const moved = await eventually(readMoved, (value) => value === 6);
    step('the moved boundary is drawn at frame 6', moved === 6, String(moved));
}
await snap('w5v-attributes-lanes');
await axe('the video tracks editor');

// Exports from the UI's export modal: COCO video carries tracks and attributes.
await page.click('#export-btn');
await page.locator('#export-modal.is-open').waitFor();
step('the box project export offers COCO and MOT', await page.locator('.format-option[data-value="COCO_VIDEO"]').isVisible()
    && await page.locator('.format-option[data-value="MOT"]').isVisible());
await snap('w5v-export-modal');
await page.click('#export-cancel');
const exported = await page.evaluate(async (project) => {
    const out = {};
    for (const format of ['COCO_VIDEO', 'MOT']) {
        const response = await fetch(`/api/v1/projects/${project}/exports`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ format }),
        });
        const bytes = await response.arrayBuffer();
        out[format] = [response.status, bytes.byteLength];
    }
    return out;
}, TRACKS);
step('COCO video and MOT export from the box project', exported.COCO_VIDEO[0] === 200 && exported.COCO_VIDEO[1] > 200
    && exported.MOT[0] === 200 && exported.MOT[1] > 200, JSON.stringify(exported));

// ------------------------------------------------------- video keypoints
await openVideo(POSE);
step('the Video Keypoints project opens with the keypoints tool', await page.locator('#keypoints-mode').isVisible()
    && await page.evaluate(async () => (await import('/static/js/video_globals.js')).globals.mode) === 'keypoints');

const placePose = async (x0) => {
    for (const [x, y] of [[x0 + 5, 65], [x0 + 95, 65], [x0 + 95, 155], [x0 + 5, 155]]) {
        await clickVideo(x, y);
    }
    await page.waitForTimeout(300);
};
await placePose(40);
text = (await panelText()).toLowerCase();
step('placing a pose commits it and shows its keypoints', text.includes('keypoints on frame') && text.includes('4 / 4')
    && text.includes('4 keyframed, 0 interpolated, 0 not visible'), text.slice(0, 220).replace(/\n/g, ' | '));
await save();
await goFrame(10);
await placePose(90);
await page.waitForTimeout(300);
text = (await panelText()).toLowerCase();
step('the second keyframe pose is placed on frame 10', text.includes('4 / 4'), text.slice(0, 120));
await save();
await goFrame(0);
await page.keyboard.press('i');
await goFrame(10);
await page.keyboard.press('o');
await page.keyboard.press('t');
await page.locator('#tracker-modal.is-open').waitFor();
const keypointMethods = await page.locator('.method-option:visible').evaluateAll((els) => els.map((e) => e.dataset.method));
step('the keypoint tracker offers flow, interpolate and pose only',
    keypointMethods.includes('flow') && keypointMethods.includes('interpolate')
        && keypointMethods.includes('pose') && !keypointMethods.includes('cv2') && !keypointMethods.includes('sam2'),
    keypointMethods.join(','));
await page.click('.method-option[data-method="flow"]');
await runTracker('flow');
await save();
await goFrame(5);
let poseEvery = await annotations(POSE, poseVideo);
const posePred = poseEvery['5']?.predictions?.[0];
step('optical flow tracks the pose and keeps its track id', posePred?.origin === 'tracker:flow'
    && posePred?.track_id != null && posePred?.keypoints?.length === 4
    && Math.abs(posePred.keypoints[0][0] - 70) <= 4,
    JSON.stringify(posePred?.keypoints?.[0]));
const poseTrack = posePred?.track_id;

// Select the interpolated pose on frame 5: hollow joints, panel counts and ghost trail.
await page.click('#select-mode');
await clickVideo(70, 65);
await page.waitForTimeout(400);
const ghost = await page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    return {
        trail: globals.ghostTrail.slice(),
        selected: globals.selectedAnnotation && {
            type: globals.selectedAnnotation.type,
            pre: globals.selectedAnnotation.isPreannotation,
            track: globals.selectedAnnotation.track_id,
        },
        viewport: { ...globals.viewport },
    };
});
step('selecting the tracked pose shows its ghost trail', ghost.selected?.type === 'keypoints'
    && ghost.selected?.pre === true && ghost.selected?.track === poseTrack
    && ghost.trail.length >= 4, JSON.stringify({ trail: ghost.trail, selected: ghost.selected, poseTrack }));
text = (await panelText()).toLowerCase();
step('the interpolated pose reports 0 keyframed and 4 interpolated',
    text.includes('0 keyframed, 4 interpolated, 0 not visible'), text.slice(0, 200).replace(/\n/g, ' | '));
await snap('w5v-keypoints-ghost');

// Sample joint pixels: hollow on the interpolated pose, solid on the keyframe.
const selectedJointPixel = () => page.evaluate(async () => {
    const { globals } = await import('/static/js/video_globals.js');
    const joint = globals.selectedAnnotation?.keypoints?.[0] ?? [0, 0];
    const canvas = globals.canvas;
    const ctx = canvas.getContext('2d');
    const x = Math.round(globals.viewport.x + joint[0] * globals.viewport.zoom);
    const y = Math.round(globals.viewport.y + joint[1] * globals.viewport.zoom);
    const ratio = canvas.width / canvas.clientWidth;
    const data = ctx.getImageData(Math.round(x * ratio), Math.round(y * ratio), 1, 1).data;
    return { joint, pixel: [data[0], data[1], data[2]] };
});
const hollow = (await selectedJointPixel()).pixel;
const pixelAt = (jx, jy) => page.evaluate(async ([x, y]) => {
    const { globals } = await import('/static/js/video_globals.js');
    const canvas = globals.canvas;
    const ctx = canvas.getContext('2d');
    const cx = Math.round(globals.viewport.x + x * globals.viewport.zoom);
    const cy = Math.round(globals.viewport.y + y * globals.viewport.zoom);
    const ratio = canvas.width / canvas.clientWidth;
    const data = ctx.getImageData(Math.round(cx * ratio), Math.round(cy * ratio), 1, 1).data;
    return [data[0], data[1], data[2]];
}, [jx, jy]);
await goFrame(0);
await page.waitForTimeout(300);
const solid = await pixelAt(45, 65);
step('interpolated joints are drawn hollow and keyframed ones solid',
    hollow.every((v) => v > 190) && solid.some((v) => v < 190),
    JSON.stringify({ hollow, solid }));
await goFrame(5);
await clickVideo(115, 110);
await page.waitForTimeout(400);

// Make keyframe from the panel (the pose on frame 5 becomes human).
await page.locator('#video-object-panel .vv-object__actions button', { hasText: 'Make keyframe' }).click();
await page.waitForTimeout(400);
await save();
poseEvery = await annotations(POSE, poseVideo);
step('Make keyframe turns the tracked pose into a keyframe on this frame',
    poseEvery['5']?.annotations?.[0]?.type === 'keypoints'
        && !(poseEvery['5']?.predictions ?? []).some((p) => p.track_id === poseTrack));
await snap('w5v-keypoints-keyframe');

// Track points from the keyframe on frame 0 to the end with the panel button.
await goFrame(0);
await page.click('#select-mode');
await clickVideo(45, 65);
await page.waitForTimeout(300);
const trackBtn = page.locator('#video-object-panel .vv-object__actions button', { hasText: 'Track points' });
step('the keypoints panel offers Track points to the last frame', await trackBtn.isVisible()
    && (await trackBtn.innerText()).includes('19'), await trackBtn.innerText().catch(() => ''));
const flowStart = page.waitForResponse((r) => /\/videos\/\d+\/tracking$/.test(r.url()) && r.request().method() === 'POST');
await trackBtn.click();
const flowJob = await (await flowStart).json();
const flowNote = page.locator(`.vf-tray .vf-note[data-job="${flowJob.id}"]:not([data-running])`);
await flowNote.waitFor({ timeout: 120000 });
await page.waitForTimeout(500);
poseEvery = await annotations(POSE, poseVideo);
step('Track points follows the pose through the end of the clip',
    poseEvery['15']?.predictions?.[0]?.origin === 'tracker:flow'
        && poseEvery['15'].predictions[0].track_id === poseTrack,
    JSON.stringify(poseEvery['15']?.predictions?.[0]?.keypoints?.[0]));

// Keyboard-only path: K makes a tracked pose on frame 12 a keyframe.
await goFrame(12);
await page.click('#select-mode');
await clickVideo(150, 110);
await page.waitForTimeout(300);
await page.keyboard.press('k');
await save();
poseEvery = await annotations(POSE, poseVideo);
step('K makes a tracked pose a keyframe from the keyboard',
    poseEvery['12']?.annotations?.[0]?.type === 'keypoints'
        && !(poseEvery['12']?.predictions ?? []).some(p => p.track_id === poseTrack),
    JSON.stringify((poseEvery['12']?.annotations ?? []).map(a => a.type)));

await axe('the video keypoints editor');
await page.click('#export-btn');
await page.locator('#export-modal.is-open').waitFor();
const poseFormats = await page.locator('.format-option').evaluateAll((els) => els.map((e) => e.dataset.value));
step('the keypoints export modal offers COCO video and CVAT XML',
    poseFormats.length === 2 && poseFormats.includes('COCO_VIDEO') && poseFormats.includes('CVAT_XML'),
    poseFormats.join(','));
await page.click('#export-cancel');
const poseExport = await page.evaluate(async (project) => {
    const response = await fetch(`/api/v1/projects/${project}/exports`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ format: 'COCO_VIDEO' }),
    });
    return [response.status, (await response.arrayBuffer()).byteLength];
}, POSE);
step('the keypoints project exports COCO video', poseExport[0] === 200 && poseExport[1] > 200, JSON.stringify(poseExport));

step('no page or console errors', pageErrors.length === 0 && consoleErrors.length === 0,
    [...pageErrors, ...consoleErrors].join(' | ').slice(0, 300));

console.log(`RESULT ${passed} passed, ${failed} failed`);
await browser.close();
process.exit(failed ? 1 : 0);
