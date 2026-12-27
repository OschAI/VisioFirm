/**
 * Two people answer the fields of one item, or mark one video: who saves
 * second is asked, and until they answer, nothing of theirs goes over the
 * work of the first, whatever they do.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { BASE, RUN, call, chip, chipSays, finish, login, openEditor, openVideo, press, problems, session, step } from './keyboard-lib.mjs';
import { openShapes } from './shapes-lib.mjs';
import { videoProject } from './video-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

// Its modules are those of /dev/js/, which video-lib.mjs looks into.

const page = await login('pwuser');
const mate = await login('outsider');
const { slug: org } = await call(page, 'POST', '/orgs', { name: `Two ${RUN}` });
await call(page, 'PUT', `/orgs/${org}/members`, { username: 'outsider', role: 'editor' });
const told = JSON.stringify;
const FIELDS = [{ key: 'device', type: 'text' }, { key: 'note', type: 'text' }];
const question = page.locator('.vf-note', { hasText: 'someone changed' });
const answer = async (name) => {
    await question.getByRole('button', { name }).click();
    await settled(page);
};
/** Forget what the browser logs of the saves refused here. */
const expected = (from) => problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/412|DISCONNECTED|Could not load/.test(text)));

/** Give a project these fields, and tasks. */
async function withSchema(name, tasks = []) {
    const doc = await call(page, 'GET', `/projects/${name}/schema`);
    delete doc.version;
    const answered = await call(page, 'PUT', `/projects/${name}/schema`, { document: { ...doc, fields: FIELDS, tasks: [...doc.tasks, ...tasks] } });
    if (answered.detail) throw new Error(told(answered));
}

/** What the server has of an item: "device, note | events | segments". */
const reader = (path) => async () => {
    const { values, events, segments } = await call(page, 'GET', path);
    return `${values.device ?? '-'}, ${values.note ?? '-'} | ${events.map(({ frame }) => frame)} | ${segments.map((one) => `${one.frame}-${one.end_frame}`)}`;
};
/** The next of these saves is stored, and its answer lost; `resend` waits for that, and has it made again. */
async function loseAnswer(pattern) {
    let done = false;
    await page.route(pattern, async (route) => {
        // The editor's saves name what they are over; what is put here for a colleague does not.
        if (route.request().method() !== 'PUT' || !route.request().headers()['if-match']) return route.fallback();
        // One made again by itself does not get there: what is tested is what comes before the next.
        if (!done) await route.fetch();
        done = true;
        return route.abort('internetdisconnected');
    });
    return async () => {
        await eventually(() => done);
        await chipSays(page, /retry/);
        await page.unroute(pattern);
        await page.evaluate(() => window.dispatchEvent(new Event('online')));
        await settled(page);
    };
}
const type = async (field, text) => {
    await field.fill(text);
    await field.blur();
    await settled(page);
};

await session('a video', async () => {
    const from = problems.length;
    const { name, id } = await videoProject(page, 'TwoVideo', { org });
    await withSchema(name, [{ key: 'placed', name: 'Placed', type: 'event', classes: [{ name: 'placed' }] },
        { key: 'hidden', name: 'Hidden', type: 'segment', classes: [{ name: 'hidden' }] }]);
    const path = `/projects/${name}/items/${id}/response?set=0`;
    const stored = reader(path);
    const theirs = (device, frame) => call(mate, 'PUT', path, { values: { device }, events: [{ task: 'placed', label: 'placed', frame, values: {} }],
        segments: [{ task: 'hidden', label: 'hidden', frame: 3, end_frame: 6, values: {} }] });
    await openVideo(page, name);
    const note = page.locator('#video-fields-panel').getByLabel(/note/i).first();
    await note.waitFor();
    await type(note, 'one');
    await type(note, 'two');
    step('one\'s own edits follow each other unasked', await stored() === '-, two |  | ' && await question.count() === 0, await stored());

    await theirs('TC52', 9);
    const before = await stored();
    await type(note, 'mine');
    step('an edit does not go over a colleague\'s fields and marks', await stored() === before, await stored());
    step('but asks', await question.getByRole('button', { name: 'Overwrite' }).count() === 1);
    await type(note, 'mine, again');
    step('nor does the next, with the question open', await stored() === before && await question.count() === 1, await stored());
    await page.locator('#video-canvas').click({ position: { x: 5, y: 5 } });
    await press(page, 'm');
    await settled(page);
    step('nor a mark on the timeline', await stored() === before && await question.count() === 1, await stored());
    await press(page, 'Control+s');
    await settled(page);
    step('nor a save by hand', await stored() === before && await question.count() === 1, await stored());
    await page.locator('.video-item').first().click();
    await settled(page);
    step('nor opening a video', await stored() === before && await question.count() === 1, await stored());
    step('and the work is still in the page', await note.inputValue() === 'mine, again', await note.inputValue());
    await answer('Overwrite');
    step('"Overwrite" stores all of it', await eventually(stored, (all) => all === '-, mine, again | 0 | ') === '-, mine, again | 0 | ', await stored());
    await type(note, 'after');
    step('and the next edit goes through', await stored() === '-, after | 0 | ' && await question.count() === 0, await stored());

    await theirs('TC69', 7);
    await type(note, 'mine');
    const resend = await loseAnswer('**/response?**');
    await answer('Overwrite');
    await resend();
    step('nor is it asked about one\'s own "Overwrite", whose answer was lost', await question.count() === 0 && await stored() === '-, mine | 0 | ', `${await question.count()} ${await stored()}`);

    await theirs('TC70', 7);
    await type(note, 'mine, too');
    await theirs('TC71', 7);
    await answer('Overwrite');
    step('"Overwrite" is only over what was asked about', await question.count() === 1 && await stored() === 'TC71, - | 7 | 3-6', await stored());
    await theirs('TC70', 7);
    const answers = '**/response?**';
    await page.route(answers, (route) => route.abort('internetdisconnected'));
    await answer('Take theirs');
    step('"Take theirs", which cannot be reached, leaves mine and the question', await question.count() === 1 && await note.inputValue() === 'mine, too'
        && /^Not saved/.test(await chip(page)), `${await question.count()} ${await note.inputValue()} ${await chip(page)}`);
    await page.unroute(answers);
    await answer('Take theirs');
    await eventually(() => page.locator('#video-fields-panel').getByLabel(/device/i).first().inputValue(), (value) => value === 'TC70');
    step('"Take theirs" shows theirs', await note.inputValue() === '' && await stored() === 'TC70, - | 7 | 3-6', await stored());
    await type(note, 'beside');
    step('to go on from', await stored() === 'TC70, beside | 7 | 3-6' && await question.count() === 0, await stored());

    const heard = await loseAnswer('**/response?**');
    await type(note, 'unheard');
    await theirs('TC72', 7);
    await heard();
    await answer('Take theirs');
    await eventually(() => page.locator('#video-fields-panel').getByLabel(/device/i).first().inputValue(), (value) => value === 'TC72');
    // As this page had once sent it: a colleague's all the same.
    await call(mate, 'PUT', path, { values: { device: 'TC70', note: 'unheard' }, events: [{ task: 'placed', label: 'placed', frame: 7, values: {} }],
        segments: [{ task: 'hidden', label: 'hidden', frame: 3, end_frame: 6, values: {} }] });
    await type(note, 'later');
    step('what was once sent from here is asked about when a colleague puts it back', await question.count() === 1 && await stored() === 'TC70, unheard | 7 | 3-6', `${await question.count()} ${await stored()}`);
    if (await question.count()) await answer('Overwrite');
    await chipSays(page);
    expected(from);
});

await session('a picture', async () => {
    const from = problems.length;
    const { name } = await call(page, 'POST', '/projects', { name: `TwoPicture${RUN}`, setup_type: 'Bounding Box', classes: ['car'], upload_id: null, org });
    await page.evaluate(async (folder) => {
        const form = new FormData();
        for (const file of ['a.png', 'b.png']) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 320, height: 240 });
            canvas.getContext('2d').fillRect(0, 0, 320, 240);
            form.append('files', await new Promise((done) => { canvas.toBlob(done, 'image/png'); }), file);
        }
        await fetch(`/api/v1/projects/${folder}/images`, { method: 'POST', body: form });
    }, name);
    await withSchema(name);
    const { items } = await eventually(() => call(page, 'GET', `/projects/${name}/images/page?limit=10`), (found) => found.items?.length === 2);
    const path = `/projects/${name}/items/${items.find((one) => (one.filename ?? one.name) === 'a.png').id}/response?set=0`;
    const stored = reader(path);
    await visit(page, `${BASE}/annotation/${name}`);
    await page.locator('#image-grid .vb-cell', { hasText: 'a.png' }).click();
    await press(page, 'f');
    await page.locator('.ma-rail-btn[data-pane="fields"]').click();
    const note = page.locator('#editor-fields').getByLabel(/note/i).first();
    await note.waitFor();
    await type(note, 'one');
    step('one\'s own edit is stored', await stored() === '-, one |  | ', await stored());
    await call(mate, 'PUT', path, { values: { device: 'TC52' }, events: [], segments: [] });
    const before = await stored();
    await type(note, 'mine');
    step('the next does not go over a colleague\'s', await stored() === before, await stored());
    step('but asks', await question.getByRole('button', { name: 'Overwrite' }).count() === 1);
    await note.fill('mine, again');
    await note.blur();
    await press(page, 'ArrowRight');
    await settled(page);
    step('nor does leaving the picture', await stored() === before && await question.count() === 1, await stored());
    await press(page, 'ArrowLeft');
    await eventually(() => note.inputValue(), (value) => value === 'mine, again');
    await settled(page);
    step('nor coming back, where the work still is', await stored() === before && await note.inputValue() === 'mine, again', `${await stored()} / ${await note.inputValue()}`);
    await answer('Overwrite');
    step('"Overwrite" stores it', await eventually(stored, (all) => all === '-, mine, again |  | ') === '-, mine, again |  | ', await stored());
    expected(from);
});

await session('the shapes of a picture', async () => {
    const from = problems.length;
    const shape = (x, y) => ({ type: 'rect', label: 'car', bbox: [x, y, 100, 80] });
    const name = await openShapes(page, 'TwoShapes', 'Bounding Box', [shape(200, 150)]);
    const image = `/projects/${name}/images/shot_1.png/annotations`;
    const stored = async () => (await call(page, 'GET', image)).annotations.map(({ bbox: [x, y] }) => [x, y].map(Math.round).join()).sort().join(' ');
    const theirs = (...shapes) => call(page, 'PUT', image, { draft: true, annotations: shapes });
    await theirs(shape(400, 300));
    await press(page, 'Control+Shift+S');
    await question.waitFor();
    step('a save over someone else\'s is asked about', await stored() === '400,300', await stored());
    await theirs(shape(400, 300), shape(600, 300));
    await answer('Overwrite');
    step('"Overwrite" is only over what was asked about', await eventually(async () => await question.count() === 1 && /^Not saved/.test(await chip(page))) && await stored() === '400,300 600,300', await stored());
    await answer('Overwrite');
    step('and stores one\'s own when nothing came since', await eventually(stored, (all) => all === '200,150') === '200,150', await stored());

    await chipSays(page, /^Saved/);
    await theirs(shape(400, 300));
    await openEditor(page, name);
    await theirs(shape(600, 300));
    await press(page, 'Control+Shift+S');
    await question.waitFor();
    const resend = await loseAnswer('**/images/*/annotations');
    await answer('Overwrite');
    await resend();
    step('nor is one asked about one\'s own "Overwrite", whose answer was lost', await question.count() === 0 && await stored() === '400,300', `${await question.count()} ${await stored()}`);
    const again = await loseAnswer('**/images/*/annotations');
    await press(page, 'ArrowRight', 'ArrowLeft');
    await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.length === 1));
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.select(editor.annotations[0]);
    });
    await press(page, 'Delete', 'Control+Shift+S');
    await eventually(stored, (all) => all === '');
    await theirs(shape(600, 300));
    await again();
    step('but what came after it is', await question.count() === 1 && await stored() === '600,300', `${await question.count()} ${await stored()} ${await chip(page)}`);
    await answer('Compare & merge');
    await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.length === 1));
    // As this page had once sent it: theirs all the same, since what they had before was taken in.
    await theirs();
    await press(page, 'Control+Shift+S');
    await settled(page);
    step('and so is theirs after a merge, when it is what was once sent from here', await question.count() === 1 && await stored() === '', `${await question.count()} ${await stored()} ${await chip(page)}`);
    if (await question.count()) await answer('Overwrite');
    await chipSays(page, /^Saved/);
    expected(from);
});

await session('text still being typed', async () => {
    const { name, id } = await videoProject(page, 'TypedVideo');
    await withSchema(name);
    const stored = reader(`/projects/${name}/items/${id}/response?set=0`);
    await openVideo(page, name);
    const inVideo = page.locator('#video-fields-panel').getByLabel(/note/i).first();
    await inVideo.fill('in a video');
    await press(page, 'Control+s');
    step('Ctrl+S takes in what is typed in a video\'s field', await eventually(stored, (all) => all.startsWith('-, in a video')) === '-, in a video |  | ', await stored());
    step('which keeps the focus', await inVideo.evaluate((field) => field === document.activeElement));
    step('and all is saved', /^(Draft s|S)aved/.test(await chipSays(page)), await chip(page));

    const picture = await openShapes(page, 'TypedPicture', 'Bounding Box', [{ type: 'rect', label: 'car', bbox: [200, 150, 300, 200] }]);
    const doc = await call(page, 'GET', `/projects/${picture}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'colour', type: 'text' }];
    await call(page, 'PUT', `/projects/${picture}/schema`, { document: { ...doc, fields: FIELDS } });
    await openEditor(page, picture);
    const { items } = await call(page, 'GET', `/projects/${picture}/images/page?limit=10`);
    const answers = reader(`/projects/${picture}/items/${items.find((one) => (one.filename ?? one.name) === 'shot_1.png').id}/response?set=0`);
    await page.locator('.ma-rail-btn[data-pane="fields"]').click();
    await page.locator('#editor-fields').getByLabel(/note/i).first().fill('in a picture');
    await press(page, 'Control+Shift+S');
    step('and an approval by key what is typed in a picture\'s', await eventually(answers, (all) => all.startsWith('-, in a picture')) === '-, in a picture |  | ', await answers());
    const image = () => call(page, 'GET', `/projects/${picture}/images/shot_1.png/annotations`);
    step('which is approved', (await eventually(image, (all) => all.reviewed)).reviewed);

    await openEditor(page, picture);
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.select(editor.annotations[0]);
    });
    await page.locator('#pane-object').getByLabel(/colour/i).first().fill('red');
    await press(page, 'Control+s');
    const colour = async () => (await image()).annotations[0]?.attributes?.colour;
    step('and an object\'s attribute', await eventually(colour, (value) => value === 'red') === 'red', told(await colour()));

    await openEditor(page, picture);
    await page.locator('.ma-rail-btn[data-pane="comments"]').click();
    const comment = page.locator('#comment-body');
    await comment.fill('half a comment');
    await press(page, 'Control+Shift+S');
    await settled(page);
    step('a comment being written stays as it is', await comment.inputValue() === 'half a comment');
});

await session('each one\'s own pass', async () => {
    const answers = (who, set) => call(who, 'GET', `/projects/${name}/items/${id}/response?set=${set}`).then(({ values }) => told(values));
    const name = await openShapes(page, 'TwoPasses', 'Bounding Box', [], ['car'], 2, { org });
    await call(page, 'PUT', `/projects/${name}/images/shot_1.png/predictions`,
        { predictions: [{ label: 'car', bbox: [200, 150, 100, 80], confidence: 0.9 }], origin: 'model:x', replace: false });
    const doc = await call(page, 'GET', `/projects/${name}/schema`);
    delete doc.version;
    await call(page, 'PUT', `/projects/${name}/schema`, { document: { ...doc, fields: [{ key: 'tags', type: 'multi', group: 'Tags', options: ['indoor', 'blurry'] }] } });
    const { id } = (await call(page, 'GET', `/projects/${name}/images/page?limit=2`)).items.find((one) => one.filename === 'shot_1.png');
    const sets = () => call(page, 'GET', `/projects/${name}/images/shot_1.png/sets`).then((found) => found.sets);
    const tag = (who, value) => who.locator(`#tag-bar .tag-chip[data-value="${value}"]`);
    const isOn = (who, value) => tag(who, value).evaluate((chip) => chip.getAttribute('aria-pressed') === 'true');
    const both = [page, mate];
    for (const who of both) {
        await openEditor(who, name);
        await who.locator('.ma-tab', { hasText: 'My annotation' }).click();
        await settled(who);
        await tag(who, 'indoor').click();
    }
    await tag(mate, 'blurry').click();
    await press(mate, 'ArrowRight', 'ArrowLeft');
    await settled(mate);
    step('tags wait in the page while suggestions are undecided', (await sets()).length === 0 && await isOn(mate, 'blurry'), told(await sets()));
    for (const who of both) {
        await who.locator('#approve-btn').click();
        await who.locator('.ma-tab.is-active', { hasText: 'submitted' }).waitFor();
        await settled(who);
    }
    const [mine, theirs] = await sets();
    step('both submit, and neither is asked about the other\'s', await question.count() + await mate.locator('.vf-note', { hasText: 'someone changed' }).count() === 0);
    step('each pass has its own tags', await answers(page, mine.id) === '{"tags":["indoor"]}' && await answers(mate, theirs.id) === '{"tags":["indoor","blurry"]}',
        `${await answers(page, mine.id)} ${await answers(mate, theirs.id)}`);
    step('and the final annotation none', await answers(page, 0) === '{}', await answers(page, 0));
    step('one\'s own are still in view', await isOn(page, 'indoor'));
    await page.locator('.ma-tab', { hasText: 'Compare' }).click();
    await page.locator('#compare-approve').click();
    await eventually(() => answers(page, 0), (values) => values !== '{}');
    step('the merge answers what most of them did', await answers(page, 0) === '{"tags":["indoor"]}', await answers(page, 0));

    await press(page, 'ArrowRight');
    await page.locator('.ma-tab', { hasText: 'My annotation' }).click();
    await settled(page);
    await tag(page, 'blurry').click();
    await page.locator('.ma-tab.is-active', { hasText: 'draft' }).waitFor();
    step('without suggestions a tag starts the pass', true);
});

await session('the label schema', async () => {
    const from = problems.length;
    const { name } = await videoProject(page, 'TwoSchema', { org });
    await withSchema(name);
    const path = `/projects/${name}/schema`;
    const stored = async () => {
        const doc = await call(page, 'GET', path);
        return [doc.fields, doc.columns, doc.tasks[0].classes].map((list) => list.map((one) => one.name ?? one.key).join()).join(' | ');
    };
    const addField = async (key) => {
        await page.click('#field-add');
        const dialog = page.locator('dialog[open]');
        await dialog.locator('input[aria-label="Name"]').fill(key);
        await dialog.locator('button[type="submit"]').click();
        await page.locator(`#fields-outline .vf-outline-row[data-field="${key}"]`).waitFor();
    };
    const told = () => page.locator('#schema-feedback').innerText();
    await visit(page, `${BASE}/projects/${name}/settings#tasks`);
    await page.locator('#fields-outline .vf-outline-row[data-field="note"]').waitFor();
    // Beside something unsaved, the field waits for Save changes.
    await page.getByLabel('Agreement weight for note').fill('2');
    await page.getByLabel('Agreement weight for note').press('Enter');
    await addField('mine');

    const doc = await call(mate, 'GET', path);
    await call(mate, 'PUT', path, { document: { ...doc, fields: [...doc.fields, { key: 'theirs', type: 'text' }] } });
    await call(mate, 'POST', `/projects/${name}/columns`, { name: 'Batch', source: { type: 'meta', meta: 'batch' } });
    await call(mate, 'POST', `/projects/${name}/classes`, { classes: ['theirs'] });
    const before = await stored();
    await page.click('#schema-save');
    const said = await eventually(told, (text) => /somebody else/i.test(text));
    step('a save does not take away what a colleague added', await stored() === before, await stored());
    step('but says that they changed it', /somebody else/i.test(said), said);
    step('and shows their field beside one\'s own', await page.locator('#fields-outline .vf-outline-row[data-field="theirs"]').count() === 1
        && await page.locator('#fields-outline .vf-outline-row[data-field="mine"]').count() === 1);
    await page.click('#schema-save');
    const both = await eventually(stored, (all) => all.includes('mine'));
    step('a second save keeps both', both === 'device,note,theirs,mine | Batch | box,van,theirs', both);
    expected(from);
});

await session('the attributes of a class', async () => {
    const from = problems.length;
    const { name } = await videoProject(page, 'TwoClass', { org });
    const path = `/projects/${name}/classes/box/schema`;
    await call(page, 'PUT', path, { attributes: [{ key: 'colour', type: 'text' }] });
    const stored = async () => (await call(page, 'GET', path)).attributes.map(({ key, required }) => `${key}${required ? '!' : ''}`).join();
    await visit(page, `${BASE}/projects/${name}/settings#tasks`);
    const dialog = page.locator('.vf-schema-dialog');
    const save = async () => {
        await dialog.getByRole('button', { name: 'Save', exact: true }).click();
        await settled(page);
    };
    const add = async (key) => {
        await page.getByLabel('Edit attributes and skeleton for box').click();
        await dialog.getByRole('button', { name: 'Add attribute' }).click();
        await dialog.locator('tbody tr').last().getByLabel('Name', { exact: true }).fill(key);
    };
    await add('mine');
    await call(mate, 'PUT', path, { attributes: [{ key: 'colour', type: 'text', required: true }, { key: 'theirs', type: 'text' }] });
    await save();
    const said = await eventually(() => dialog.locator('.vf-flash').innerText(), (text) => /somebody else/i.test(text)).catch(() => 'the dialog is gone');
    step('a save does not take away what a colleague changed', await stored() === 'colour!,theirs', await stored());
    step('but says that they changed it', /somebody else/i.test(said), said);
    const keys = await dialog.getByLabel('Name', { exact: true }).evaluateAll((inputs) => inputs.map(({ value }) => value).join());
    step('and has theirs with what was typed', keys === 'colour,theirs,mine', keys);
    await save();
    step('a second save keeps both', await eventually(stored, (all) => all.includes('mine')) === 'colour!,theirs,mine', await stored());
    await dialog.waitFor({ state: 'detached' });

    await add('last');
    await call(mate, 'POST', `/projects/${name}/classes`, { classes: ['other'] });
    await save();
    step('a change of something else asks nothing', await eventually(stored, (all) => all.includes('last')) === 'colour!,theirs,mine,last', await stored());
    expected(from);
});

await page.goto(`${BASE}/dashboard/`);
await finish();
