/**
 * Two people change the label schema on the settings page: what only one changed is
 * taken, what both changed is asked, and what has no place any more is named. Text
 * being typed is never lost, and nobody is asked about their own save.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser` and `outsider`.
 */
import { BASE, call, finish, login, problems, RUN, session, step } from './keyboard-lib.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

const page = await login('pwuser');
const mate = await login('outsider');
const { slug: org } = await call(page, 'POST', '/orgs', { name: `Together ${RUN}` });
await call(page, 'PUT', `/orgs/${org}/members`, { username: 'outsider', role: 'editor' });
const told = JSON.stringify;
/** Forget what the browser logs of the saves refused here. */
const expected = (from) => problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/40[49]|412/.test(text)));

const dialog = page.locator('.vf-schema-dialog');
const merging = page.locator('.vf-merge-dialog');
const area = page.locator('#schema-json');
const said = () => page.locator('#schema-feedback').innerText();
const saveSchema = async () => {
    await page.click('#schema-save');
    await settled(page);
};
/** The status counts what is typed as unsaved. */
const status = () => page.locator('#schema-status').innerText();
const readOf = (name) => () => call(page, 'GET', `/projects/${name}/schema`);
const storedClass = async (name, cls) => (await readOf(name)()).tasks[0].classes.find((one) => one.name === cls);

/** A project of `box` and `van`, open on its settings page. */
async function open(title) {
    const { name } = await call(page, 'POST', '/projects', { name: `${title}${RUN}`, setup_type: 'Bounding Box', classes: ['box', 'van'], upload_id: null, org });
    await call(page, 'PUT', `/projects/${name}/classes/box/schema`, { attributes: [{ key: 'colour', type: 'select', options: ['red', 'blue'] }] });
    await visit(page, `${BASE}/projects/${name}/settings`);
    await page.locator('#fields-outline').getByText('colour').first().waitFor();
    return name;
}
/** Change the schema as a colleague. */
async function theirs(name, how) {
    const doc = await call(mate, 'GET', `/projects/${name}/schema`);
    how(doc);
    const answer = await call(mate, 'PUT', `/projects/${name}/schema`, { document: doc, confirm: true });
    if (!answer.applied) throw new Error(told(answer));
}
async function typeJson(how) {
    await page.click('#schema-tab-json');
    const doc = JSON.parse(await area.inputValue());
    how(doc);
    await area.fill(told(doc));
}
async function openClass(name) {
    await page.getByLabel(`Edit attributes and skeleton for ${name}`).click();
    await settled(page);
}
async function addAttribute(key) {
    await dialog.getByRole('button', { name: 'Add attribute' }).click();
    await dialog.locator('tbody tr').last().getByLabel('Name', { exact: true }).fill(key);
}
async function saveClass() {
    await dialog.getByRole('button', { name: 'Save', exact: true }).click();
    await settled(page);
}
const closed = () => dialog.waitFor({ state: 'detached' });
const keysTyped = () => dialog.getByLabel('Name', { exact: true }).evaluateAll((inputs) => inputs.map(({ value }) => value).join());
const pick = (side) => merging.locator(`[data-side="${side}"]`).first().click();
const go = async () => {
    await merging.getByRole('button', { name: 'Continue' }).click();
    await settled(page);
};
/** What the dialog about both changes says; `none` when it is not there. */
const mergeAsks = async (none) => (await merging.isVisible() ? merging.innerText() : none);

await session('JSON typed, and a save on another card', async () => {
    const from = problems.length;
    const name = await open('Typed');
    await typeJson((doc) => { doc.fields.push({ key: 'typed', type: 'text' }); });
    await theirs(name, (doc) => { doc.tasks[0].classes[1].hotkey = 'v'; });
    await openClass('box');
    await addAttribute('mine');
    await saveClass();
    await closed();
    step('the text stays as it was typed', (await area.inputValue()).includes('"typed"') && !(await area.inputValue()).includes('"mine"'));
    await saveSchema();
    const answer = await status();
    step('it is saved without a question about one\'s own save', /^Saved/.test(answer) && await page.locator('dialog[open]').count() === 0, answer);
    const doc = await readOf(name)();
    step('with what the other card stored', told(doc.tasks[0].classes[0].attributes.map(({ key }) => key)) === '["colour","mine"]', told(doc.tasks[0].classes[0]));
    step('and with a colleague\'s change', doc.tasks[0].classes[1].hotkey === 'v' && doc.fields.some(({ key }) => key === 'typed'), told(doc.tasks[0].classes[1]));

    await typeJson((made) => { made.fields.push({ key: 'second', type: 'text' }); });
    await page.click('#schema-tab-builder');
    await theirs(name, (made) => { made.tasks[0].classes[0].attributes[0].required = true; });
    await openClass('van');
    await addAttribute('also');
    await saveClass();
    await closed();
    await saveSchema();
    await eventually(readOf(name), (made) => made.fields.length === 2);
    const box = await storedClass(name, 'box');
    step('text taken in the builder takes back nothing either', box.attributes[0].required === true, told(box.attributes[0]));
    expected(from);
});

await session('both changed a task', async () => {
    const from = problems.length;
    const name = await open('BothTask');
    const weigh = page.getByLabel(/agreement weight/i).first();
    await weigh.fill('3');
    await weigh.press('Enter');
    await theirs(name, (doc) => { doc.tasks[0].name = 'Vehicles'; });
    await saveSchema();
    step('the first save says that somebody else changed it', /somebody else/i.test(await said()), await said());
    await saveSchema();
    const [task] = (await readOf(name)()).tasks;
    step('different keys of it: both stand', task.name === 'Vehicles' && task.agreement_weight === 3, `${task.name} ${task.agreement_weight}`);

    await weigh.fill('4');
    await weigh.press('Enter');
    await theirs(name, (doc) => { doc.tasks[0].agreement_weight = 5; });
    await saveSchema();
    const asked = await mergeAsks('not asked');
    step('the same key: both values are shown', /agreement weight/.test(asked) && /Yours\s+4/.test(asked) && /Stored now\s+5/.test(asked), asked);
    step('and one has to be picked', await merging.getByRole('button', { name: 'Continue' }).isDisabled());
    await page.keyboard.press('Escape');
    await settled(page);
    step('left, nothing is lost', await weigh.inputValue() === '4' && (await readOf(name)()).tasks[0].agreement_weight === 5);
    await saveSchema();
    await pick('theirs');
    await go();
    await eventually(() => weigh.inputValue(), (value) => value === '5');
    step('"Stored now" takes theirs', await weigh.inputValue() === '5');
    expected(from);
});

await session('a class renamed meanwhile, in the builder', async () => {
    const from = problems.length;
    const name = await open('Renamed');
    await typeJson((doc) => { doc.tasks[0].classes[0].attributes.push({ key: 'mine', type: 'text' }); doc.fields.push({ key: 'site', type: 'text' }); });
    await call(mate, 'POST', `/projects/${name}/classes/box/rename`, { new_name: 'auto' });
    await saveSchema();
    const named = await mergeAsks('not named');
    step('what no longer has a place is named', /No longer has a place/i.test(named) && /class “box”/.test(named), named);
    step('with its text, to copy', /"mine"/.test(await merging.locator('textarea').inputValue()));
    await go();
    await saveSchema();
    const doc = await readOf(name)();
    step('and the rest is saved', doc.fields.length === 1 && told(doc.tasks[0].classes.map((cls) => cls.name)) === '["auto","van"]', told(doc.tasks[0].classes.map((cls) => cls.name)));

    await page.click('#schema-tab-builder');
    await page.getByLabel(/agreement weight/i).first().fill('2');
    await page.getByLabel(/agreement weight/i).first().press('Enter');
    const field = page.getByLabel('Rename van');
    await field.fill('lorry');
    await field.press('Enter');
    await page.locator('#fields-outline').getByText('lorry').first().waitFor();
    await saveSchema();
    const after = await status();
    step('a class one renames oneself asks nothing', /^Saved/.test(after) && await page.locator('dialog[open]').count() === 0, after);
    expected(from);
});

await session('the class dialog, its class changed meanwhile', async () => {
    const from = problems.length;
    const name = await open('Dialog');
    await openClass('box');
    await dialog.getByRole('button', { name: 'More settings' }).click();
    await dialog.getByLabel('Required').first().check();
    await theirs(name, (doc) => { doc.tasks[0].classes[0].attributes[0].description = 'Of the paint'; });
    await saveClass();
    await dialog.getByText('Somebody else').waitFor();
    await saveClass();
    await closed();
    const [colour] = (await storedClass(name, 'box')).attributes;
    step('of one attribute, both changes stand', colour.required === true && colour.description === 'Of the paint', told(colour));

    await openClass('box');
    await addAttribute('mine');
    const answer = await hold(page, /\/classes\/box\/schema/, { times: 1 });
    await saveClass();
    await answer.asked;
    await addAttribute('later');
    await answer.release();
    step('typed while it is saved: it stays', await dialog.isVisible() && await keysTyped() === 'colour,mine,later', await dialog.isVisible() ? await keysTyped() : 'the dialog is gone');
    if (!await dialog.isVisible()) { await openClass('box'); await addAttribute('later'); }
    await saveClass();
    await closed();
    step('and is saved next', told((await storedClass(name, 'box')).attributes.map(({ key }) => key)) === '["colour","mine","later"]');

    await openClass('box');
    await addAttribute('typed');
    await call(mate, 'POST', `/projects/${name}/classes/box/rename`, { new_name: 'auto' });
    await saveClass();
    const gone = await eventually(() => dialog.locator('.vf-flash').innerText(), (text) => text.length > 20);
    step('renamed by somebody else, it says so', /renamed or deleted “box”/.test(gone), gone);
    step('and keeps what was typed', /typed$/.test(await keysTyped()), await keysTyped());
    const offer = dialog.locator('.vf-flash').getByRole('button', { name: 'auto' });
    step('and offers the class it can be now', await offer.count() === 1);
    if (await offer.count()) await offer.click();
    await closed();
    const auto = await storedClass(name, 'auto');
    step('which then has it', auto.attributes.some(({ key }) => key === 'typed'), told(auto.attributes.map(({ key }) => key)));
    step('and the page lists it', await eventually(() => page.locator('#class-list li[data-class="auto"]').count()) === 1);
    if (await dialog.isVisible()) await page.keyboard.press('Escape');

    await page.reload();
    await settled(page);
    await openClass('van');
    await addAttribute('typed');
    await call(mate, 'DELETE', `/projects/${name}/classes/van?delete_annotations=true`);
    await saveClass();
    await eventually(() => dialog.locator('.vf-flash').innerText(), (text) => text.length > 10);
    step('deleted, what was typed is there to copy', await keysTyped() === 'typed' && /renamed or deleted “van”/.test(await dialog.locator('.vf-flash').innerText()));
    await page.keyboard.press('Escape');
    expected(from);
});

await session('a class renamed by oneself while its JSON is typed', async () => {
    const from = problems.length;
    const name = await open('OwnName');
    await typeJson((doc) => { doc.tasks[0].classes[0].attributes.push({ key: 'mine', type: 'text' }); });
    const field = page.locator('#class-list').getByLabel('Rename box');
    await field.fill('auto');
    await field.press('Enter');
    await page.locator('#classes-feedback', { hasText: 'Renamed' }).waitFor();
    await saveSchema();
    const answer = await status();
    step('nothing is asked or told of it', /^Saved/.test(answer) && await page.locator('dialog[open]').count() === 0, answer);
    const auto = await storedClass(name, 'auto');
    step('and what was typed is under the new name', auto.attributes.map(({ key }) => key).join() === 'colour,mine', told(auto));
    expected(from);
});

await session('a settings form that a colleague saves too', async () => {
    const from = problems.length;
    const name = await open('Forms');
    const stored = () => call(page, 'GET', `/projects/${name}/settings`);
    const save = async (form) => {
        await page.click(`#${form}-form button[type="submit"]`);
        await settled(page);
        await page.locator(`#${form}-feedback`, { hasText: 'Saved' }).waitFor();
    };
    await call(mate, 'PATCH', `/projects/${name}/settings`, { description: 'Theirs', preannotation: { review_threshold: 0.7 } });
    await page.fill('#general-form [name="labeling_guide"]', 'Mine');
    await save('general');
    await page.locator('#preannotation-form [name="box_threshold"]').fill('0.5');
    await save('preannotation');
    const { description, labeling_guide: guide, preannotation } = await stored();
    step('what one did not change stays as the other stored it', description === 'Theirs' && preannotation.review_threshold === 0.7, told([description, preannotation]));
    step('and what one changed is stored', guide === 'Mine' && preannotation.box_threshold === 0.5, told([guide, preannotation]));
    expected(from);
});

await session('a task renamed by two', async () => {
    const from = problems.length;
    const name = await open('TwoNames');
    const [{ key }] = await call(page, 'GET', `/projects/${name}/tasks`);
    const field = page.locator('#task-list li input').first();
    const nameNow = async () => (await call(page, 'GET', `/projects/${name}/tasks`))[0].name;
    await call(mate, 'PATCH', `/projects/${name}/tasks/${key}`, { name: 'Theirs' });
    await field.fill('Mine');
    await field.press('Tab');
    await settled(page);
    const asked = await mergeAsks('not asked');
    step('which name stays is asked', /Mine/.test(asked) && /Theirs/.test(asked) && await nameNow() === 'Theirs', asked);
    await pick('mine');
    await go();
    step('and stored', await eventually(nameNow, (now) => now === 'Mine') === 'Mine');

    await page.locator('#tasks-feedback', { hasText: 'Renamed' }).waitFor();
    await field.fill('Half typ');
    const reading = page.waitForResponse(/\/tasks\?archived/);
    await page.evaluate(() => document.querySelector('#class-list li:last-child button[aria-label^="Move"]:not([disabled])').click());
    await reading;
    await settled(page);
    step('the order of the classes is saved', /Order saved/.test(await page.locator('#classes-feedback').innerText()));
    step('a name still being typed stays when the list is read again', await field.inputValue() === 'Half typ' && await nameNow() === 'Mine', `${await field.inputValue()} / ${await nameNow()}`);
    await field.press('Tab');
    await settled(page);
    step('and is stored once it is left', await nameNow() === 'Half typ' && await field.inputValue() === 'Half typ', `${await field.inputValue()} / ${await nameNow()}`);
    expected(from);
});

await page.goto(`${BASE}/dashboard/`);
await finish();
