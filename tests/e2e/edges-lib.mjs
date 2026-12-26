/**
 * What the suites of edits, saves and actions in odd places share: two members
 * of an organisation, projects of their own, and reading and pressing what an
 * editor shows. `fresh` is a session that starts clean.
 */
import { BASE, call, login, problems, RUN, session } from './keyboard-lib.mjs';
import { videoProject as seededVideo } from './video-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

export const owner = await login('pwuser');
export const mate = await login('mate');
export const org = (await call(owner, 'POST', '/orgs', { name: `Edges ${RUN}` })).slug;
await call(owner, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
await call(owner, 'PUT', '/me/shortcuts', { shortcuts: {} });

/** A project with three 960x640 pictures. */
export async function project(name, body) {
    const made = await call(owner, 'POST', '/projects', { name: `${name}${RUN}`, upload_id: null, org, ...body });
    if (!made.name) throw new Error(`${name}: ${JSON.stringify(made)}`);
    await owner.evaluate(async (folder) => {
        const form = new FormData();
        for (let i = 0; i < 3; i++) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 960, height: 640 });
            const g = canvas.getContext('2d');
            g.fillStyle = `hsl(${200 + i * 30} 25% 75%)`;
            g.fillRect(0, 0, 960, 640);
            g.fillStyle = '#b4472e';
            g.fillRect(120, 160, 160, 110);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), `shot_${i + 1}.png`);
        }
        await fetch(`/api/v1/projects/${folder}/images`, { method: 'POST', body: form });
    }, made.name);
    await eventually(() => call(owner, 'GET', `/projects/${made.name}/images/page?limit=10`), (p) => p.items?.length === 3);
    return made.name;
}

export const task = (type, classes, name = type) => ({ key: type, name, type, classes });
export const write = (name, image, annotations, path = 'annotations') =>
    call(owner, 'PUT', `/projects/${name}/images/${image}/${path}`, { draft: true, annotations });
export const stored = async (name, image, page = owner) =>
    (await call(page, 'GET', `/projects/${name}/images/${image}/annotations`)).annotations.map((a) => a.label);
export const isSaved = (text) => /^(Draft saved|Saved)/.test(text);

export const choose = (page, index) => page.evaluate(async (i) => {
    const { editor: g } = await import('/dev/js/editor.js');
    g.select(g.annotations[i]);
}, index);

/** Problems since `from` that a test brought about itself. */
export const expected = (from, pattern) =>
    problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !pattern.test(text)));
export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
export const tab = (page, text) => page.locator('#annotation-tabs .ma-tab', { hasText: text });

/** Follow the way out of the editor; true when it asks first, and then stay. */
export async function leavingAsks(page) {
    await page.locator('a.dashboard').evaluate((link) => link.click());
    const asked = await eventually(() => page.locator('.vf-dialog:modal', { hasText: 'Leave with unsaved edits?' }).count()
        .catch(() => 0), (n) => n > 0);
    if (asked) await page.locator('.vf-dialog:modal button', { hasText: 'Stay' }).click();
    return Boolean(asked);
}

export const BOXES = [{ label: 'car', bbox: [120, 160, 160, 110] }, { label: 'van', bbox: [380, 220, 120, 90] }];

export const SHAPES = {
    'Bounding Box': { label: 'car', bbox: [120, 160, 160, 110] },
    'Oriented Bounding Box': { label: 'car', bbox: [120, 160, 160, 110], rotation: 10 },
    Segmentation: { label: 'car', segmentation: [120, 160, 280, 160, 280, 270, 120, 270] },
    Classification: { label: 'car' },
    'Text Recognition (OCR)': { label: 'car', bbox: [120, 160, 160, 110], text: 'One', reading_order: 1 },
    keypoints: { label: 'car', keypoints: [[120, 160, 2], [280, 270, 2]] },
    polyline: { label: 'car', points: [[120, 160], [280, 160], [280, 270]] },
    point: { label: 'car', points: [[200, 200]] },
};

/** A session that what an earlier one left unsaved does not hold back, with autosave on. */
export const fresh = (name, run) => session(name, async () => {
    const before = problems.length;
    for (const page of [owner, mate]) await page.goto(`${BASE}/dashboard/`);
    expected(before, /beforeunload/);
    await call(owner, 'PATCH', '/me/preferences', { autosave: true });
    await run();
});

/** Each project is left with the edits its actions made. */
export const leavingEdits = (run) => async () => {
    const before = problems.length;
    await run();
    expected(before, /beforeunload/);
};

export const video = (page) => page.evaluate(async () => {
    const { editor } = await import('/dev/js/video.js');
    return {
        frame: editor.index, objects: editor.annotations.length, mode: editor.tool, cls: editor.className,
        dirty: editor.unsaved, id: editor.id, drawing: editor.draft?.points?.length ?? 0,
        events: editor.events.length,
        labels: editor.annotations.map((a) => a.label),
    };
});

export async function drag(page, selector, from, to) {
    const at = await page.locator(selector).boundingBox();
    const [cx, cy] = [at.x + at.width / 2, at.y + at.height / 2];
    await page.mouse.move(cx + from[0], cy + from[1]);
    await page.mouse.down();
    await page.mouse.move(cx + to[0], cy + to[1], { steps: 4 });
    await page.mouse.up();
}

export async function clickAt(page, selector, ...points) {
    const at = await page.locator(selector).boundingBox();
    for (const [dx, dy] of points) {
        await page.mouse.move(at.x + at.width / 2 + dx, at.y + at.height / 2 + dy, { steps: 2 });
        await page.mouse.down();
        await page.mouse.up();
        await page.evaluate(() => new Promise(requestAnimationFrame));
    }
}

/** A project of its own with a video. */
export const videoProject = async (name, body) => (await seededVideo(owner, name, { org, ...body })).name;

/** An editor whose items are scenes or photographs, opened on its first. */
export async function openImage(page, name) {
    await visit(page, `${BASE}/annotation/${name}`);
    await page.locator('#viewport-btn-grid').focus();
    await page.keyboard.press('Enter');
    await eventually(() => page.evaluate(async () => Boolean((await import('/dev/js/editor.js')).editor.url)));
    await settled(page);
}

export async function shoot(page, name) {
    if (process.env.VF_SHOTS) await page.screenshot({ path: `${process.env.VF_SHOTS}/${name}.png` });
}

/** How far each part of `selector` sticks out of the box that clips it, and what covers its middle. */
export const cut = (page, selector) => page.evaluate((wanted) => [...document.querySelectorAll(wanted)]
    .filter((element) => element.offsetParent !== null).map((element) => {
        const r = element.getBoundingClientRect();
        let out = 0;
        for (let box = element.parentElement; box; box = box.parentElement) {
            const style = getComputedStyle(box);
            if (style.overflowX === 'visible' && style.overflowY === 'visible') continue;
            const b = box.getBoundingClientRect();
            out = Math.max(out, b.left - r.left, r.right - b.right, b.top - r.top, r.bottom - b.bottom);
        }
        const over = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        const covered = !over || !(element.contains(over) || over.contains(element));
        return { text: (element.id || element.textContent).trim().slice(0, 30), out: Math.round(out), covered };
    }).filter((part) => part.out > 1 || part.covered), selector);
