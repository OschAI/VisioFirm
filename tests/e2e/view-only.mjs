/**
 * What someone who may only look gets in each editor: the work of the others,
 * to go through, play and select, and nothing that changes it. And what someone
 * gets whom a plugin lets annotate, and nothing beyond that.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { createHash } from 'node:crypto';
import { BASE, call, finish, login, openEditor, openVideo, press, RUN, session, step } from './keyboard-lib.mjs';
import { onPage, openShapes } from './shapes-lib.mjs';
import { drag, shownFrame, state, videoProject } from './video-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

const owner = await login('pwuser');
const page = await login('outsider');
const told = JSON.stringify;
const { slug: org } = await call(owner, 'POST', '/orgs', { name: `Look ${RUN}` });
await call(owner, 'PUT', `/orgs/${org}/members`, { username: 'outsider', role: 'viewer' });
/** Those of these controls that are there to be used. */
const usable = (...selectors) => page.evaluate((all) => all.filter((one) => [...document.querySelectorAll(one)].some((control) =>
    control.checkVisibility() && !control.matches(':disabled') && !control.closest('[inert]'))), selectors);
const TOOLS = ['#rect-mode', '#polygon-mode', '#keypoints-mode', '#box3d-mode', '#magic-mode', '#undo-btn', '#redo-btn', '#delete-btn', '#duplicate-btn',
    '#save-btn', '#approve-btn', '.class-tag-label', '#save-chip'];
/** Leave, and say whether the browser asked about unsaved work. */
async function leaves() {
    let asked = false;
    page.once('dialog', () => { asked = true; });
    await page.goto(`${BASE}/dashboard/`);
    return !asked;
}

await session('a video', async () => {
    const { name, id } = await videoProject(owner, 'LookVideo', { org });
    const at = `/projects/${name}/videos/${id}`;
    await call(owner, 'PUT', `${at}/frames/0/annotations`, { annotations: [{ type: 'rect', label: 'box', bbox: [20, 170, 60, 40] }], draft: true });
    const stored = async () => told(Object.entries(await call(owner, 'GET', `${at}/annotations`)).map(([frame, { annotations }]) => [frame, annotations.map((a) => a.bbox)]));
    const before = await stored();
    await openVideo(page, name);
    const there = await usable(...TOOLS, '#accept-btn', '#vf-tracker-btn', '#delete-in-range > button');
    step('no control that changes anything', there.length === 0, there.join());
    await press(page, '1', 'r');
    await drag(page, [200, 20], [260, 50]);
    await page.mouse.up();
    await drag(page, [50, 190], [120, 100]);
    await page.mouse.up();
    const after = await state(page);
    step('a drag draws nothing and moves nothing', after.boxes.join(';') === '20,170,60,40' && after.unsaved === 0 && !after.drawing, told(after));
    step('a press selects', after.selected === 0, told(after));
    await drag(page, [80, 210], [120, 230]);
    await page.mouse.up();
    await press(page, 'Delete', 'Control+z', 'Control+s', 'Control+d', 't');
    step('nor does a corner or a key', (await state(page)).boxes.join(';') === '20,170,60,40' && (await state(page)).unsaved === 0
        && await page.locator('.modal.is-open').count() === 0, told(await state(page)));
    await press(page, 'ArrowRight', 'ArrowRight');
    await settled(page);
    step('it is stepped through', (await shownFrame(page)).pictured === 2, told(await shownFrame(page)));
    await press(page, 'Space');
    step('and played', await eventually(async () => (await state(page)).index, (index) => index > 5) > 5);
    step('and left without a question', await leaves());
    step('the server has what it had', await stored() === before, await stored());
});

/** A floor with a block on it, as a point cloud. */
function room() {
    const points = [];
    for (let x = -2; x < 2; x += 0.04) for (let y = -2; y < 2; y += 0.04) points.push([x, y, 0]);
    for (let x = 0.8; x < 1.2; x += 0.04) for (let y = 0.3; y < 0.7; y += 0.04) for (let z = 0.04; z < 0.4; z += 0.04) points.push([x, y, z]);
    return `ply\nformat ascii 1.0\nelement vertex ${points.length}\nproperty float x\nproperty float y\nproperty float z\nend_header\n`
        + `${points.map((point) => point.map((v) => v.toFixed(3)).join(' ')).join('\n')}\n`;
}

await session('a 3D scene', async () => {
    const data = room();
    const upload = await owner.evaluate(async ([text, checksum]) => {
        const { upload_id } = await (await fetch('/api/v1/uploads', { method: 'POST' })).json();
        for (const [method, path, fields] of [['PUT', 'chunks', { file_id: 'r', chunk_index: '0', chunk: new Blob([text]) }],
            ['POST', 'files', { file_id: 'r', filename: 'room.ply', total_chunks: '1', checksum }]]) {
            const form = new FormData();
            for (const [key, value] of Object.entries(fields)) form.append(key, value);
            const answer = await fetch(`/api/v1/uploads/${upload_id}/${path}`, { method, body: form });
            if (!answer.ok) throw new Error(await answer.text());
        }
        return upload_id;
    }, [data, createHash('md5').update(data).digest('hex')]);
    const { name } = await call(owner, 'POST', '/projects', { name: `LookScene${RUN}`, setup_type: '3D Scene', classes: ['crate'], upload_id: upload, org });
    const path = `/projects/${name}/images/room.ply/annotations`;
    await eventually(async () => (await call(owner, 'GET', `/projects/${name}/scenes/room.ply`)).ready);
    const box3d = { cx: 1, cy: 0.5, cz: 0.2, length: 0.4, width: 0.4, height: 0.4, yaw: 0, pitch: 0, roll: 0 };
    await call(owner, 'PUT', path, { annotations: [{ type: 'box3d', label: 'crate', box3d }], draft: true });
    const stored = async () => told((await call(owner, 'GET', path)).annotations.map((a) => a.box3d));
    const before = await stored();
    await visit(page, `${BASE}/annotation/${name}`);
    await page.locator('#image-grid .vb-cell', { hasText: 'room' }).click();
    await eventually(() => page.locator('#view3d-stage').getAttribute('data-scene'), (scene) => scene === 'room.ply');
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.select(editor.annotations[0]);
    });
    await page.locator('#box-view-top').waitFor();
    await settled(page);
    const there = await usable(...TOOLS, '#box3d-width', '#box3d-yaw', '#box3d-panel [data-rotate]', '#box3d-fit', '#box3d-delete', '#scene-reorient');
    step('no control that changes anything', there.length === 0, there.join());
    step('the numbers of the selected box are shown', await page.locator('#box3d-width').inputValue() === '0.4', await page.locator('#box3d-width').inputValue());
    const top = await page.locator('#box-view-top').boundingBox();
    const [x, y] = [top.x + top.width / 2, top.y + top.height / 2];
    await page.mouse.move(x, y);
    step('a side view does not offer to move it', await page.locator('#box-view-top').evaluate((view) => view.style.cursor) === 'pointer');
    await page.mouse.down();
    await page.mouse.move(x + 30, y, { steps: 4 });
    await page.mouse.up();
    await press(page, 'ArrowLeft', 'Delete', 'Control+z');
    await settled(page);
    const now = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => a.box3d));
    step('nor lets it', now.length === 1 && now[0].cx === 1 && now[0].cy === 0.5, told(now));
    step('it is left without a question', await leaves());
    step('the server has what it had', await stored() === before, await stored());
});

/** One dark picture in a project. */
const withPicture = (name) => owner.evaluate(async (folder) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: 960, height: 640 });
    canvas.getContext('2d').fillRect(0, 0, 960, 640);
    const form = new FormData();
    form.append('files', await new Promise((done) => { canvas.toBlob(done, 'image/png'); }), 'shot.png');
    await fetch(`/api/v1/projects/${folder}/images`, { method: 'POST', body: form });
}, name);

await session('a picture', async () => {
    const { name } = await call(owner, 'POST', '/projects', { name: `LookPicture${RUN}`, setup_type: 'Bounding Box', classes: ['car'], upload_id: null, org });
    await withPicture(name);
    await call(owner, 'PUT', `/projects/${name}/images/shot.png/predictions`, { predictions: [{ label: 'car', bbox: [100, 100, 100, 80], confidence: 0.9 }] });
    await openEditor(page, name);
    const seen = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => a.isPreannotation).join());
    step('what a model suggested is seen', await seen() === 'true', await seen());
    await page.evaluate(async () => { const { editor } = await import('/dev/js/editor.js'); editor.select(editor.annotations[0]); });
    await settled(page);
    const there = await usable(...TOOLS, '#accept-suggestion', '#reject-suggestion');
    step('no control that changes anything', there.length === 0, there.join());
    const at = await page.locator('#labeling-canvas').boundingBox();
    await press(page, '1', 'r');
    await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2);
    await page.mouse.down();
    await page.mouse.move(at.x + at.width / 2 + 80, at.y + at.height / 2 + 60, { steps: 4 });
    await page.mouse.up();
    step('a drag draws nothing', await seen() === 'true', await seen());
    await press(page, 'u', 'y');
    step('and no key accepts what is suggested', await seen() === 'true', await seen());
    step('and it is left without a question', await leaves());

    // The depth there is can be looked at; estimating stores one, and is for who can write.
    const { name: lifted } = await call(owner, 'POST', '/projects', { name: `LookDepth${RUN}`, setup_type: '3D Bounding Box', classes: ['car'], upload_id: null, org });
    await withPicture(lifted);
    await openEditor(page, lifted);
    step('no depth is estimated', await page.locator('#depth-reestimate').isDisabled() && await page.locator('#depth-model').isDisabled());
    const asked = [];
    page.on('request', (request) => { if (request.method() === 'POST' && request.url().endsWith('/depth')) asked.push(request.url()); });
    await page.click('.view-switch-btn[data-view="depth"]');
    await page.getByText('This image has no depth map yet').waitFor({ timeout: 8000 });
    step('the depth view says that there is none, and asks for none', asked.length === 0, asked.join());
});

await session('one who may only annotate', async () => {
    const { name } = await call(owner, 'POST', '/projects', { name: `Annotators${RUN}`, setup_type: 'Bounding Box', classes: ['car'], upload_id: null });
    await withPicture(name);
    await owner.request.post(`${BASE}/dev/only-annotated/${name}`);
    await visit(owner, `${BASE}/projects/${name}/settings`);
    await owner.locator('#class-list [data-class="car"]').waitFor();
    const card = owner.locator('#classes');
    const open = await card.locator('input:enabled, button:enabled').evaluateAll((all) => all.map((each) => each.getAttribute('aria-label') ?? each.textContent));
    step('the settings let them add a class, and change none', open.join('|') === 'New classes|Add', open.join('|'));
    step('and say so', /You can add classes, but not change these/.test(await card.innerText()), await card.innerText());
    await owner.fill('#class-add input', 'van');
    await owner.click('#class-add button');
    await card.locator('[data-class="van"]').waitFor();
    const kept = (await call(owner, 'GET', `/projects/${name}/classes`)).join();
    step('it is added', kept === 'car,van', kept);

    const { name: reviewed } = await call(owner, 'POST', '/projects', { name: `Reviewed${RUN}`, setup_type: 'Bounding Box', classes: ['car'], upload_id: null });
    await withPicture(reviewed);
    await call(owner, 'PATCH', `/projects/${reviewed}/settings`, { workflow: { review: 'all' } });
    await owner.request.post(`${BASE}/dev/only-annotated/${reviewed}`);
    const panel = owner.locator('#bulk-panel');
    const choices = async (nth) => (await panel.locator('select').nth(nth).locator('option').allTextContents()).join('|');
    const inBulk = async (project) => {
        await visit(owner, `${BASE}/annotation/${project}`);
        await owner.click('#bulk-btn');
        return [await choices(0), await choices(1)];
    };
    const [actions, stages] = await inBulk(name);
    step('many images at once: what they may, no more', actions === 'Set status|Tag|Flag for review', actions);
    const [, waiting] = await inBulk(reviewed);
    step('nor is it chosen beforehand', await panel.locator('select').nth(1).inputValue() === 'submitted', await panel.locator('select').nth(1).inputValue());
    step('and Done only where nobody reviews', stages.endsWith('Rework|Done') && waiting.endsWith('Rework'), `${stages} ${waiting}`);
});

await session('what others drew on a picture', async () => {
    const mask = (x, y, across, down) => ({ size: [640, 960], counts: [x * 640 + y,
        ...Array.from({ length: across - 1 }, () => [down, 640 - down]).flat(), down, (960 - x - across) * 640 + 640 - y - down] });
    const kinds = [
        ['Box', 'Bounding Box', { type: 'rect', bbox: [200, 150, 300, 200] }],
        ['Outline', 'Segmentation', { type: 'polygon', points: [[200, 150], [500, 150], [500, 350], [200, 350]] }],
        ['Map', 'Semantic Segmentation', { bbox: [200, 150, 300, 200], mask: mask(200, 150, 300, 200) }],
        ['Lines', 'text_region', { type: 'rect', bbox: [200, 150, 300, 200], text: 'EXIT' }],
    ];
    for (const [kind, setup, shape] of kinds) {
        const name = await openShapes(owner, `Look${kind}`, setup, [], ['car', 'van'], 1, { org });
        const doc = await call(owner, 'GET', `/projects/${name}/schema`);
        delete doc.version;
        doc.tasks[0].classes[0].attributes = [{ key: 'colour', type: 'text' }];
        await call(owner, 'PUT', `/projects/${name}/schema`, { document: doc });
        const path = `/projects/${name}/images/shot_1.png/annotations`;
        const put = await call(owner, 'PUT', path, { draft: true, annotations: [{ label: 'car', attributes: { colour: 'red' }, ...shape }] });
        if (put?.detail) throw new Error(told(put));
        const stored = async () => told((await call(owner, 'GET', path)).annotations);
        const before = await stored();
        await openEditor(page, name);
        await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.length));
        const selected = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.selected?.label ?? null);
        await page.mouse.move(...await onPage(page, 350, 200));
        await page.mouse.down();
        await page.mouse.move(...await onPage(page, 420, 260), { steps: 4 });
        await page.mouse.up();
        step(`${kind}: a press selects`, await eventually(selected) === 'car', told(await selected()));
        const value = page.locator('#pane-object').getByLabel(/colour/i).first();
        if (kind === 'Lines') await page.locator('.ma-rail-btn[data-pane="object"]').click();
        const reads = await value.inputValue().catch(() => null);
        step(`${kind}: its attributes are read`, reads === 'red' && !await value.isEditable(), told(reads));
        await page.locator('#labeling-canvas').focus().catch(() => null);
        await press(page, 'ArrowLeft', '2', 'Delete', 'Control+d', 'Control+z', 'Alt+ArrowUp', 'Control+s');
        await page.mouse.click(...await onPage(page, 800, 500));
        step(`${kind}: a press beside it lets go`, await selected() === null, told(await selected()));
        step(`${kind}: nothing is changed`, await stored() === before && await leaves(), await stored());
    }
});

await owner.goto(`${BASE}/dashboard/`);
await finish();
