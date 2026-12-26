/**
 * The project's settings page while its requests take their time: what is
 * edited meanwhile stays, a dialog left does nothing more, nothing is sent
 * twice, and what fails is said.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, RUN, call, finish, problems, session, step } from './keyboard-lib.mjs';
import { FAILED, PATHS, forgive, look, open, page, width } from './settings-lib.mjs';
import { eventually, hold, holdAnswer, settled, visit } from './waits.mjs';

const status = () => page.locator('#schema-status').innerText();
const outlined = (cls) => page.locator(`#fields-outline [data-class="${cls}"]`);
const weight = () => page.getByLabel('Agreement weight for site');
const saveSchema = '#schema-save';

await session('a schema edited while it is saved', async () => {
    const name = await open('Saved');
    await weight().fill('2');
    await weight().press('Enter');
    const saving = await hold(page, PATHS.schema, { times: 1 });
    await page.click(saveSchema);
    await saving.asked;
    await weight().fill('3');
    await weight().press('Enter');
    await saving.release();
    step('what was changed meanwhile stays, unsaved', await weight().inputValue() === '3' && /unsaved/i.test(await status()), await status());
    await page.click(saveSchema);
    await settled(page);
    await eventually(status, (text) => /^Saved/.test(text));
    step('and is saved next', (await call(page, 'GET', `/projects/${name}/schema`)).field_weights.site === 3);
});

await session('a class changed on its card, a dialog open', async () => {
    await open('Beside');
    const reading = await hold(page, PATHS.schema, { times: 1 });
    await page.getByLabel('Move van up').click();
    await reading.asked;
    await outlined('car').getByLabel('Add attribute to car').click();
    await page.locator('.vf-sdialog').getByLabel('Name', { exact: true }).fill('colour');
    await page.getByLabel('Values', { exact: true }).fill('red, blue');
    await reading.release();
    await page.locator('.vf-sdialog').getByRole('button', { name: 'Save', exact: true }).click();
    step('the attribute is in the class, as it is now', await eventually(() => outlined('car').locator('[data-attr="colour"]').count()) === 1
        && await outlined('car').evaluate((el) => el.previousElementSibling.dataset.class === 'van'));
});

await session('a schema read twice', async () => {
    const name = await open('Twice', { loaded: false });
    // Answered before a class is added, it comes after.
    const first = await holdAnswer(page, PATHS.schema, { times: 1 });
    await page.goto(`${BASE}/projects/${name}/settings`);
    await first.asked;
    await page.fill('#class-add input', 'tram');
    await page.click('#class-add button');
    await eventually(() => outlined('tram').count());
    await first.release();
    step('the answer that comes last is not the one that counts', await outlined('tram').count() === 1);
});

await session('a schema that cannot be read', async () => {
    const name = await open('Unread', { loaded: false });
    await page.route(PATHS.schema, (route) => route.fulfill(FAILED));
    await visit(page, `${BASE}/projects/${name}/settings`);
    step('nothing can be edited', await page.locator('#field-add').isDisabled() && await page.locator('#column-add').isDisabled());
    await page.unroute(PATHS.schema);
    await page.locator('#schema-feedback').getByRole('button', { name: 'Try again' }).click();
    step('and trying again reads it', await eventually(() => outlined('car').count()) === 1 && await page.locator('#field-add').isEnabled());
    forgive('500');
});

await session('the schema typed as JSON', async () => {
    const name = await open('Typed');
    await page.click('#schema-tab-json');
    const text = await page.locator('#schema-json').inputValue();
    await page.locator('#schema-json').fill(text.replace('"site"', '"place"'));
    step('typed is unsaved', /unsaved/i.test(await status()) && await page.locator(saveSchema).isEnabled(), await status());
    await page.click(saveSchema);
    await settled(page);
    const apply = page.locator('.vf-impact-dialog').getByRole('button', { name: /Apply/ });
    if (await apply.isVisible()) await apply.click();
    await settled(page);
    await eventually(status, (now) => /^Saved/.test(now));
    step('and can be saved from there', (await call(page, 'GET', `/projects/${name}/schema`)).fields[0].key === 'place');
    await page.locator('#schema-json').fill((await page.locator('#schema-json').inputValue()).replace('"place"', '"spot"'));
    const card = await page.locator('#tasks').innerText();
    step('one thing is said of it: saved or not', /unsaved/i.test(await status()) && !/Saved/.test(card), card.slice(0, 400));
    forgive('409');
});

await session('a copy left while it loads', async () => {
    await call(page, 'POST', `/projects/${await open('Source')}/classes?task=box`, { classes: ['tram'] });
    await open('Copy');
    const listing = await hold(page, /\/api\/v1\/projects(\?|$)/);
    await page.locator('#schema-copy').dispatchEvent('click');
    await listing.asked;
    await page.locator('#schema-copy').dispatchEvent('click');
    await listing.release();
    step('pressed twice, it asks once', await page.locator('dialog.vf-sdialog').count() === 1);
    await page.locator('dialog.vf-sdialog').last().locator('select').selectOption(`Source${RUN}`);
    const reading = await hold(page, PATHS.schema);
    await page.getByRole('button', { name: 'Copy schema' }).last().click();
    await reading.asked;
    await page.keyboard.press('Escape');
    await reading.release();
    step('left, it copies nothing', /^Saved/.test(await status()), await status());
});

await session('a task that cannot be added', async () => {
    const name = await open('Added');
    const pick = async () => {
        await page.click('#task-add');
        await page.click('#task-picker [data-type="polygon"]');
        await page.fill('#task-picker input[aria-label="Task name"]', 'Outlines');
    };
    await pick();
    await page.route(/\/tasks$/, (route) => route.fulfill(FAILED));
    await page.click('#task-picker button[type="submit"]');
    await page.locator('#tasks-feedback .vf-flash-error').waitFor();
    step('refused, what was typed stays', await page.locator('#task-picker').isVisible()
        && await page.locator('#task-picker input[aria-label="Task name"]').inputValue() === 'Outlines');
    await page.unroute(/\/tasks$/);
    if (await page.locator('#task-picker').isHidden()) await pick();
    await page.locator('#task-picker form').evaluate((form) => { form.requestSubmit(); form.requestSubmit(); });
    await page.locator('#task-list li[data-task="outlines"]').waitFor();
    await settled(page);
    step('sent twice, it is added once', (await call(page, 'GET', `/projects/${name}/tasks`)).length === 3);
    forgive('500');
});

await session('leaving with something unsaved', async () => {
    const name = await open('Leaving');
    const asked = [];
    page.on('dialog', (dialog) => { if (dialog.type() === 'beforeunload') asked.push(dialog.type()); });
    const leaves = async (edit) => {
        await edit();
        asked.length = 0;
        await page.goto(`${BASE}/dashboard/`);
        const count = asked.length;
        await look(name);
        return count === 1;
    };
    step('without a change, nothing is asked', !await leaves(async () => {}));
    step('a name', await leaves(() => page.fill('#general-form input[name="name"]', 'Another')));
    step('a choice of the layout', await leaves(async () => { await width('van').fill('5'); await width('van').press('Enter'); }));
    step('a weight of the schema', await leaves(async () => { await weight().fill('2'); await weight().press('Enter'); }));
    step('a schema typed as JSON', await leaves(async () => { await page.click('#schema-tab-json'); await page.locator('#schema-json').press('Enter'); }));
    step('a class typed and not added', await leaves(() => page.fill('#class-add input', 'tram')));
    step('a webhook typed and not saved', await leaves(async () => {
        await page.click('#webhooks-panel [data-action="new-webhook"]');
        await page.fill('#webhooks-panel input[name="url"]', 'https://example.com/hook');
        await page.click('#webhooks-panel [data-action="new-webhook"]');
        if (await page.locator('#webhooks-panel input[name="url"]').inputValue() !== 'https://example.com/hook') throw new Error('The form was emptied');
    }));
    step('a name that is saved is not asked about', !await leaves(async () => {
        await page.fill('#general-form input[name="name"]', 'Another');
        const saving = await hold(page, `**/projects/${name}/settings`, { method: 'PATCH' });
        await page.click('#general-form button[type="submit"]');
        await saving.asked;
        await settled(page);
        const early = await page.locator('#general-feedback').innerText();
        step('it is not called saved before the server has it', early.trim() === '', early);
        await saving.release();
        await page.locator('#general-feedback', { hasText: 'Saved' }).waitFor();
    }));
    problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes('beforeunload')));
});

await session('unsaved text and the Danger zone', async () => {
    const description = page.locator('#general-form [name="description"]');
    const { slug: org } = await call(page, 'POST', '/orgs', { name: `Unsaved ${RUN}` });
    const name = `Unsaved${RUN}`;
    await call(page, 'POST', '/projects', { name, org, upload_id: null, setup_type: 'Multi-task', tasks: [
        { key: 'box', name: 'Boxes', type: 'box', classes: ['car'] }, { key: 'point', name: 'Points', type: 'point', classes: ['gate'] }] });
    await look(name);
    await description.fill('Not saved yet');
    await page.getByLabel('Delete Points').click();
    await page.click('#danger-confirm');
    await eventually(() => call(page, 'GET', `/projects/${name}/tasks`), (tasks) => tasks.length === 1);
    const listed = await eventually(() => page.locator('#task-list li').count(), (count) => count === 1);
    step('a task deleted leaves what is typed', await description.inputValue() === 'Not saved yet' && listed === 1, `${listed} tasks`);
    step('and the focus on the list', await eventually(() => page.evaluate(() => document.activeElement?.id)) === 'task-list');
    await description.fill('Not saved yet');
    await page.click('#danger [data-action="visibility"]');
    await page.click('#danger-confirm');
    await eventually(() => call(page, 'GET', `/projects/${name}/settings`), (now) => now.visibility === 'private');
    await settled(page);
    step('and so does another visibility, which the page shows', await description.inputValue() === 'Not saved yet'
        && /^Private/.test((await page.locator('#visibility-text').innerText()).trim())
        && (await page.locator('#danger [data-action="visibility"]').innerText()).trim() === 'Make visible to the workspace');
    await description.fill('Not saved yet');
    for (const action of ['archive', 'transfer', 'delete']) {
        await page.click(`#danger [data-action="${action}"]`);
        await page.locator('#danger-dialog').waitFor();
        step(`${action} says first that it will be lost`, await page.locator('#danger-dialog').getByText('not saved').isVisible());
        await page.click('#danger-cancel');
    }
    await page.click('#general-form button[type="submit"]');
    await settled(page);
    await page.locator('#general-feedback', { hasText: 'Saved' }).waitFor();
    await page.click('#danger [data-action="archive"]');
    step('saved, nothing is said of it', await page.locator('#danger-dialog').getByText('not saved').isHidden());
    await page.click('#danger-cancel');
});

await session('an old version viewed over typed JSON', async () => {
    const name = await open('Viewed');
    await weight().fill('2');
    await weight().press('Enter');
    await page.click(saveSchema);
    await settled(page);
    await eventually(status, (text) => /^Saved/.test(text));
    await page.click('#schema-tab-json');
    const area = page.locator('#schema-json');
    await area.fill((await area.inputValue()).replace('"site"', '"place"'));
    step('while it is typed, no version can be asked for', await page.locator('#schema-history').isHidden());
    await page.click('#schema-tab-builder');
    await page.locator('summary', { hasText: 'Schema versions' }).click();
    await page.getByLabel('View version 1').click();
    await page.locator('#schema-version-banner').waitFor();
    await page.getByRole('button', { name: 'Back to the current schema' }).click();
    step('what was typed is there after one was viewed', (await area.inputValue()).includes('"place"') && /unsaved/i.test(await status()), `${name} ${await status()}`);
});

await session('a field changed keeps what was not touched', async () => {
    const name = await open('Kept');
    const read = () => call(page, 'GET', `/projects/${name}/schema`);
    const before = await read();
    const attribute = { key: 'state', type: 'count', min: 1, max: 4, description: 'How many', show_if: { field: 'kind', in: ['a', 'b'] }, tolerance: 1 };
    before.tasks[0].classes[0].attributes = [{ key: 'kind', type: 'select', options: ['a', 'b', 'c'] }, attribute];
    const made = await call(page, 'PUT', `/projects/${name}/schema`, { document: { ...before, version: undefined, fields: [
        ...before.fields,
        { key: 'light', type: 'select', options: ['day', 'dusk', 'night'] }, { key: 'lanes', type: 'number' }, { key: 'road', type: 'text' },
        { key: 'glare', type: 'text', show_if: { field: 'light', in: ['day', 'dusk'] } },
        { key: 'merge', type: 'text', show_if: { field: 'lanes', in: [2, 3] } },
        { key: 'surface', type: 'text', show_if: { field: 'road', in: ['A1', 'A2'] } },
        { key: 'ramp', type: 'text', show_if: { field: 'lanes', equals: 1 } },
    ] } });
    if (!made.document) throw new Error(JSON.stringify(made));
    await look(name);
    const dialog = page.locator('dialog.vf-sdialog');
    const describe = async (key) => {
        await page.getByLabel(`Edit ${key}`, { exact: true }).click();
        const shown = await dialog.getByLabel('Show when value').inputValue();
        await dialog.getByLabel('Description').fill('Now described');
        await dialog.getByRole('button', { name: 'Save', exact: true }).click();
        await dialog.waitFor({ state: 'detached' });
        await settled(page);
        return shown;
    };
    const shown = [];
    for (const key of ['glare', 'merge', 'surface', 'ramp']) shown.push(await describe(key));
    step('a condition of several values is shown as they are', shown.join(' | ') === 'day, dusk | 2, 3 | A1, A2 | 1', shown.join(' | '));
    await eventually(status, (text) => /^Saved/.test(text));
    const conditions = (doc) => doc.fields.map(({ show_if: rule }) => rule && JSON.stringify(rule.in ?? rule.equals)).join();
    step('and is the same when another thing was changed', conditions(await read()) === conditions(made.document)
        && (await read()).fields.filter((field) => field.description === 'Now described').length === 4, conditions(await read()));

    await page.getByLabel('Edit merge', { exact: true }).click();
    await dialog.getByLabel('Show when value').fill('4, 5');
    await dialog.getByRole('button', { name: 'Save', exact: true }).click();
    await eventually(read, (doc) => doc.fields.find(({ key }) => key === 'merge').show_if.in?.includes(4));
    step('numbers typed in it are several numbers', JSON.stringify((await read()).fields.find(({ key }) => key === 'merge').show_if.in) === '[4,5]');

    await page.getByLabel('Edit attributes and skeleton for car').click();
    await page.locator('.vf-schema-dialog').getByRole('button', { name: 'More settings' }).click();
    await page.locator('.vf-schema-dialog tr[data-key="kind"]').getByLabel('Required').check();
    await page.getByRole('button', { name: 'Save', exact: true }).last().click();
    const attributes = async () => (await read()).tasks[0].classes[0].attributes;
    const now = await eventually(attributes, (all) => all[0].required);
    const was = made.document.tasks[0].classes[0].attributes[1];
    step('the class\'s own dialog keeps what it does not show', now[0].required === true && JSON.stringify(now[1]) === JSON.stringify(was), JSON.stringify(now[1]));
});

await session('the Danger zone, while it waits', async () => {
    const name = await open('Danger');
    const dialog = page.locator('#danger-dialog');
    await page.route(/\/orgs$/, (route) => route.fulfill(FAILED));
    await page.click('#danger [data-action="transfer"]');
    step('a dialog that cannot be asked says so', await eventually(() => page.locator('.vf-note', { hasText: 'Transfer ownership' }).count()) === 1);
    await page.unroute(/\/orgs$/);
    const orgs = await hold(page, /\/orgs$/);
    await page.click('#danger [data-action="transfer"]');
    await orgs.asked;
    await page.click('#danger [data-action="delete"]');
    await dialog.waitFor();
    await orgs.release();
    step('fields that come late stay out of another action\'s', await dialog.locator('select').count() === 0
        && await page.locator('#danger-dialog-title').innerText() === 'Delete this project');
    await page.click('#danger-cancel');
    const archiving = await hold(page, /\/archive$/);
    await page.click('#danger [data-action="archive"]');
    await page.click('#danger-confirm');
    await archiving.asked;
    await page.keyboard.press('Escape');
    step('what runs is not left before it is done', await dialog.isVisible());
    await archiving.release();
    await page.locator('.vf-archived-banner').waitFor();
    step('and the page goes on by itself', (await call(page, 'GET', `/projects/${name}/settings`)).archived);
    forgive('500');
});

await finish();
