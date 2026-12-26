/**
 * The classes card of a project's settings: two tasks, edits while one is on its
 * way or that fail, what is asked before a class goes, and a list that is locked.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { call, finish, problems, session, step } from './keyboard-lib.mjs';
import { FAILED, forgive, look, open, page, width } from './settings-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

const shownClasses = () => page.locator('#class-list li').evaluateAll((rows) => rows.map((row) => row.dataset.class).join());
const classesOf = async (name, task) => (await call(page, 'GET', `/projects/${name}/classes?task=${task}`)).join();
const showTask = (name) => page.locator('#class-task button', { hasText: name }).click();

/** A project whose class list a plugin locks from now on. */
async function lockedProject(title, description) {
    const name = await open(title, { loaded: false });
    await call(page, 'PATCH', `/projects/${name}/settings`, { description });
    return name;
}
const askDialog = page.locator('dialog.vf-dialog:modal');
const sentNote = page.locator('.vf-note', { hasText: 'Request sent to the leads of the project' });

await session('a locked class list', async () => {
    const name = await lockedProject('Governed', 'Locked');
    await look(name);
    const card = page.locator('#classes');
    await card.locator('[data-class="car"]').waitFor();
    step('the card says that it is locked', await card.locator('#class-lock').innerText() === 'The class list is locked. You can\u2019t change these classes.',
        await card.innerText());
    const offered = await card.locator('input:enabled, button:enabled').evaluateAll((all) => all.map((each) => each.getAttribute('aria-label') ?? each.textContent));
    step('and offers nothing that is refused', offered.join('|') === 'Boxes|Points|Edit attributes and skeleton for car|Edit attributes and skeleton for van', offered.join('|'));
    step('nor a colour', await page.locator('#layout-classes .vf-colour__preview:enabled').count() === 0);
    await open('Free');
    step('another project has no such note', await card.locator('#class-lock').count() === 0 && await card.locator('#class-add input').isEnabled(), name);
});

await session('a change of a locked class list asked for', async () => {
    const name = await lockedProject('Asked', 'Locked, ask');
    await look(name);
    const classes = () => classesOf(name, 'box');
    const requests = [];
    const refused = [];
    page.on('request', (request) => { if (request.url().endsWith('/classes/requests')) requests.push(request.postDataJSON()); });
    page.on('response', (response) => { if (response.status() >= 400) refused.push(response.url()); });
    step('the card says that it is locked, and that one can ask', await page.locator('#class-lock').innerText()
        === 'The class list is locked. You can ask for a change: the leads of the project decide.', await page.locator('#class-lock').innerText());
    await page.fill('#class-add input', 'truck');
    await page.click('#class-add button');
    await askDialog.waitFor();
    const said = await askDialog.innerText();
    step('an act offers to ask for it, and who decides', /Add truck/.test(said) && /The leads of the project decide/.test(said), said);
    await page.keyboard.press('Escape');
    step('left, nothing is asked and what was typed stays', requests.length === 0 && await page.inputValue('#class-add input') === 'truck');
    await page.click('#class-add button');
    await askDialog.getByRole('button', { name: 'Ask for this change' }).click();
    await sentNote.waitFor();
    step('sent, it says so and who decides', /They decide/.test(await sentNote.innerText()) && await page.inputValue('#class-add input') === '');
    await sentNote.getByRole('button', { name: /Dismiss|Close/ }).click();
    const field = page.getByLabel('Rename car');
    await field.fill('auto');
    await field.press('Enter');
    await askDialog.getByRole('button', { name: 'Ask for this change' }).click();
    await sentNote.waitFor();
    step('a name typed goes back to what it is', await field.inputValue() === 'car');
    await sentNote.getByRole('button', { name: /Dismiss|Close/ }).click();
    await page.getByLabel('Delete van').click();
    await askDialog.getByRole('button', { name: 'Ask for this change' }).click();
    await sentNote.waitFor();
    await sentNote.getByRole('button', { name: /Dismiss|Close/ }).click();
    await page.locator('#layout-classes tr[data-class="car"]').getByRole('button', { name: 'car colour' }).click();
    await page.locator('.vf-colour-pop:popover-open input[type="text"]').fill('#123456');
    await page.keyboard.press('Enter');
    await page.keyboard.press('Escape');
    await width('car').fill('5');
    await width('car').press('Tab');
    await page.click('#layout-save');
    await askDialog.getByRole('button', { name: 'Ask for this change' }).click();
    await sentNote.waitFor();
    const style = (await call(page, 'GET', `/projects/${name}/settings`)).annotation_style.classes.car;
    step('of a layout, the width is saved and the colour asked for', style.stroke_width === 5 && !style.stroke_color, JSON.stringify(style));
    step('each went as it was meant', JSON.stringify(requests) === JSON.stringify([
        { action: 'add', classes: ['truck'], task: 'box' }, { action: 'rename', from: 'car', to: 'auto', task: 'box' },
        { action: 'delete', name: 'van', delete_annotations: true, task: 'box' }, { action: 'recolour', name: 'car', stroke_color: '#123456' }]), JSON.stringify(requests));
    step('nothing was changed, and nothing refused', await classes() === 'car,van' && refused.length === 0, refused.join());
});

await session('a class list locked since the page opened', async () => {
    const name = await open('Since');
    await call(page, 'PATCH', `/projects/${name}/settings`, { description: 'Locked, ask' });
    await page.fill('#class-add input', 'truck');
    await page.click('#class-add button');
    await askDialog.getByRole('button', { name: 'Ask for this change' }).click();
    await sentNote.waitFor();
    step('the change is offered as a request, not told as an error', await page.locator('.vf-note--error').count() === 0
        && await page.locator('#classes-feedback').innerText() === '' && await classesOf(name, 'box') === 'car,van');
    await page.getByLabel('Delete van').click();
    await askDialog.waitFor();
    const said = await askDialog.innerText();
    step('so is deleting one, before it is asked how many objects go', /Ask for this change/.test(said) && /Delete van/.test(said), said);
    await page.keyboard.press('Escape');
    forgive('409');
});

await session('the classes of two tasks', async () => {
    const name = await open('Two');
    await call(page, 'POST', `/projects/${name}/classes?task=point`, { classes: ['lane'] });
    await look(name);
    const adding = await hold(page, /\/classes(\?|$)/, { times: 1 });
    await page.fill('#class-add input', 'tram');
    await page.click('#class-add button');
    await adding.asked;
    await showTask('Points');
    await adding.release();
    step('an answer for the task shown before leaves this one\'s', await shownClasses() === 'gate,lane', await shownClasses());
    await look(name);
    await showTask('Points');
    await page.fill('#general-form input[name="name"]', 'Two tasks');
    await page.click('#general-form button[type="submit"]');
    await page.locator('#general-feedback', { hasText: 'Saved' }).waitFor();
    await page.getByLabel('Move lane up').click();
    await page.locator('#classes-feedback .vf-flash').waitFor();
    step('after the name is saved, an order goes to the task shown', await classesOf(name, 'point') === 'lane,gate', await classesOf(name, 'point'));
});

await session('two class edits at once', async () => {
    const name = await open('Quick');
    await call(page, 'POST', `/projects/${name}/classes?task=box`, { classes: ['bus'] });
    await look(name);
    await page.getByLabel('Move bus up').evaluate((button) => { button.click(); button.click(); });
    await eventually(() => classesOf(name, 'box'), (classes) => classes.startsWith('bus'));
    step('both count', await classesOf(name, 'box') === 'bus,car,van', await classesOf(name, 'box'));
});

await session('a class renamed to another', async () => {
    const name = await open('Merged');
    await call(page, 'POST', `/projects/${name}/classes`, { classes: ['lorry'] });
    await look(name);
    const names = () => call(page, 'GET', `/projects/${name}/classes`).then((all) => JSON.stringify(all));
    const field = page.locator('#class-list li[data-class="lorry"]').getByLabel('Rename lorry');
    await field.fill('car');
    await field.press('Enter');
    const asking = page.getByRole('button', { name: 'Merge', exact: true });
    await settled(page);
    step('Enter asks before the two are merged', await asking.isVisible() && (await names()).includes('lorry'));
    if (await asking.isVisible()) await page.keyboard.press('Enter');
    step('and merges them once it is answered', await eventually(names, (all) => !all.includes('lorry')).then((all) => !all.includes('lorry')));
    await page.locator('#classes-feedback', { hasText: 'Merged' }).waitFor();
});

await session('what is asked before a class goes', async () => {
    const name = await open('Asked');
    await page.evaluate(async (folder) => {
        const canvas = Object.assign(document.createElement('canvas'), { width: 96, height: 64 });
        const form = new FormData();
        form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), 'one.png');
        await fetch(`/api/v1/projects/${folder}/images`, { method: 'POST', body: form });
    }, name);
    const box = (label, x) => ({ label, bbox: [x, 5, 10, 10] });
    await call(page, 'PUT', `/projects/${name}/images/one.png/annotations`, { draft: true, annotations: [box('car', 5)] });
    await call(page, 'PUT', `/projects/${name}/images/one.png/predictions`, { predictions: [{ ...box('car', 30), confidence: 0.9 }] });
    const dialog = page.locator('.vf-dialog[open]');
    const row = (cls) => page.locator(`#class-list li[data-class="${cls}"]`);
    const asks = async (cls, wanted, shot) => {
        await dialog.waitFor();
        const text = (await dialog.innerText()).replace(/\s+/g, ' ');
        step(`${cls}: ${shot}`, wanted.every((part) => text.includes(part)), text);
        if (process.env.VF_SHOTS) await page.screenshot({ path: `${process.env.VF_SHOTS}/${shot.replaceAll(' ', '-')}.png` });
        await page.keyboard.press('Escape');
        await settled(page);
    };
    await row('car').getByRole('button', { name: 'Delete car' }).click();
    await asks('car', ['Delete the class “car”?', 'All 2 objects of the class “car”, suggestions included, are deleted with it.'], 'how many go with it');
    await row('van').getByRole('button', { name: 'Delete van' }).click();
    await asks('van', ['Delete the class “van”?', 'No object has it yet.'], 'that none goes with it');
    await row('car').getByLabel('Rename car').fill('van');
    await row('car').getByLabel('Rename car').press('Enter');
    await asks('car', ['Merge the class “car” into “van”?', 'All 2 objects of the class “car”, suggestions included, get the class “van”.'], 'how many get the other class');
    step('left, nothing is changed', await row('car').getByLabel('Rename car').inputValue() === 'car');
});

await session('a class typed while another is added', async () => {
    await open('Typing');
    const adding = await hold(page, /\/classes(\?|$)/, { times: 1 });
    const field = page.locator('#class-add input');
    await field.fill('tram');
    await field.press('Enter');
    await adding.asked;
    await field.fill('ferry');
    await adding.release();
    await page.locator('#class-list li[data-class="tram"]').waitFor();
    step('it stays to be added next', await field.inputValue() === 'ferry', await field.inputValue());
    await field.fill('');
});

await session('a class edit that fails', async () => {
    await open('Refused');
    await width('van').fill('5');
    await width('van').press('Enter');
    await page.route(/\/classes/, (route) => route.fulfill(FAILED));
    await page.fill('#class-add input', 'tram');
    await page.click('#class-add button');
    const said = page.locator('#classes-feedback .vf-flash-error');
    await said.waitFor();
    step('what was typed stays', await page.locator('#class-add input').inputValue() === 'tram');
    await page.locator('#classes-feedback').evaluate((box) => box.replaceChildren());
    await page.getByLabel('Delete van').click();
    step('a class that cannot be asked about says so', await eventually(() => said.count()) === 1);
    await page.unroute(/\/classes/);
    await page.click('#class-add button');
    await page.locator('#class-list li[data-class="tram"]').waitFor();
    step('and a layout not saved yet stays when it works', Number(await width('van').inputValue()) === 5, await width('van').inputValue());
    forgive('500');
    problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes('beforeunload')));
});

await finish();
