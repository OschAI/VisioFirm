/**
 * What makes work with other people easy to begin: sharing a project from its
 * own page, naming an attribute and its values, and finding one's way in the
 * settings and the image browser with few keys.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser`, `mate` and `outsider`.
 */
import { BASE, RUN, axe, call, dialogOpen, finish, login, press, problems, refused, session, snap, step } from './keyboard-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

const page = await login('pwuser');
const dialog = (of) => of.locator('.ws-share');
const names = async (of) => (await dialog(of).locator('.ws-member-name').allInnerTexts()).join();

/** The browser logs the refusals asked for here; which request it was is checked by `refused`. */
const forget = (status) => problems.splice(0, problems.length, ...problems.filter((text) => !text.includes(`status of ${status}`)));

async function project(title, more = {}) {
    const made = await call(page, 'POST', '/projects', { name: `${title}${RUN}`, setup_type: 'Bounding Box', classes: ['car'], upload_id: null, ...more });
    if (!made.name) throw new Error(JSON.stringify(made));
    return made.name;
}
async function share(of, name) {
    await visit(of, `${BASE}/annotation/${name}`);
    await of.locator('#grid-view').getByRole('button', { name: 'Share' }).click();
    await dialog(of).waitFor();
    await settled(of);
}

await session('a project shared from its own page', async () => {
    const name = await project('Shared');
    await share(page, name);
    step('it says that nobody else sees the project', /Only you see this project/.test(await dialog(page).innerText()));
    const pick = dialog(page).locator('select[aria-label="Workspace"]');
    if (await pick.count()) await pick.selectOption('new');
    await dialog(page).getByLabel('Name of the new workspace').fill(`Street team ${RUN}`);
    await dialog(page).getByLabel('Username or email').fill('nobody-of-that-name');
    refused.add(`PUT /api/v1/orgs/street-team-${RUN}/members`);
    await snap(page, 'share-personal');
    await axe(page, 'the Share dialog of a personal project', '.ws-share');
    await dialog(page).getByRole('button', { name: 'Share', exact: true }).click();
    const wrong = await eventually(() => dialog(page).locator('[role="alert"]').innerText().catch(() => ''), Boolean);
    step('a name that nobody has is told, in the dialog', wrong.length > 0, wrong);
    forget(404);
    step('the project has moved by then', (await call(page, 'GET', `/projects/${name}/settings`)).org === `street-team-${RUN}`);

    await dialog(page).getByLabel('Username or email').fill('mate');
    await dialog(page).locator('select.ws-role').selectOption('viewer');
    await dialog(page).getByRole('button', { name: 'Invite', exact: true }).click();
    step('somebody with an account is in at once', await eventually(() => names(page), (all) => all.includes('mate')) === 'pwuser,mate');
    await dialog(page).getByLabel('Username or email').fill('mate');
    await dialog(page).getByRole('button', { name: 'Invite', exact: true }).click();
    const again = await eventually(() => dialog(page).locator('[role="alert"]').innerText().catch(() => ''), Boolean);
    const roles = (await call(page, 'GET', `/orgs/street-team-${RUN}/members`)).map(({ username, role }) => `${username} ${role}`).join();
    step('asked again their role stays', /member already, as viewer/.test(again) && roles === 'pwuser owner,mate viewer', `${again} ${roles}`);

    await dialog(page).getByLabel('Username or email').fill('new@people.test');
    await dialog(page).getByRole('button', { name: 'Invite', exact: true }).click();
    const link = dialog(page).locator('.ws-link-field');
    await link.waitFor();
    step('an address gets a link to pass on', (await link.inputValue()).includes('/auth/invite/') && /new@people\.test/.test(await dialog(page).innerText()));
    await snap(page, 'share-invited');
    await axe(page, 'the Share dialog of a shared project', '.ws-share');
    const loaded = page.waitForEvent('load');
    await dialog(page).getByRole('button', { name: 'Close' }).click();
    await loaded;
    await settled(page);
    step('one workspace was made', (await call(page, 'GET', '/orgs')).filter((org) => org.name.startsWith(`Street team ${RUN}`)).length === 1);

    const second = await project('Second');
    await share(page, second);
    await dialog(page).locator('select[aria-label="Workspace"]').selectOption(`street-team-${RUN}`);
    step('a new workspace is not asked for then', !await dialog(page).getByLabel('Name of the new workspace').isVisible());
    await dialog(page).getByRole('button', { name: 'Share', exact: true }).click();
    step('another project goes to the same workspace, with nobody to invite', (await eventually(() => names(page), Boolean)) === 'pwuser,mate');
});

await session('who may not invite', async () => {
    const { slug: org } = await call(page, 'POST', '/orgs', { name: `Office ${RUN}` });
    await call(page, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
    const name = await project('Office', { org });
    const mate = await login('mate');
    await share(mate, name);
    const text = await dialog(mate).innerText();
    step('an editor sees who is there, and who can invite', await names(mate) === 'pwuser,mate' && /Only an owner of Office/.test(text), text);
    step('and is offered nothing that is refused', await dialog(mate).getByRole('button', { name: /Invite|link/ }).count() === 0
        && await dialog(mate).locator('input').count() === 0);
    await press(mate, 'Escape');
    step('Escape closes it, and the focus is on its button', !await dialogOpen(mate, '.ws-share')
        && await mate.evaluate(() => document.activeElement.dataset.share !== undefined));
    refused.add(`POST /api/v1/orgs/${org}/invitations`);
    const asked = await mate.evaluate(async (slug) => (await fetch(`/api/v1/orgs/${slug}/invitations`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: null, role: 'viewer' }) })).status, org);
    forget(403);
    step('the server refuses them all the same', asked === 403, String(asked));
});

await session('an attribute in three answers', async () => {
    const name = await project('Attribute');
    await visit(page, `${BASE}/projects/${name}/settings#tasks`);
    await page.getByLabel('Add attribute to car').click();
    const form = page.locator('.vf-sdialog');
    const asked = () => form.locator('.vf-sdialog__label').evaluateAll((all) => all.filter((label) => label.checkVisibility()).map((label) => label.textContent).join());
    step('it asks for a name, a type and the values', await asked() === 'Name,Type,Values', await asked());
    await form.getByLabel('Name', { exact: true }).fill('Paint colour');
    await form.getByLabel('Values', { exact: true }).fill('red, blue');
    await snap(page, 'attribute-dialog');
    await axe(page, 'the attribute dialog', '.vf-sdialog');
    await form.getByRole('button', { name: 'Save', exact: true }).click();
    const attributes = async () => (await call(page, 'GET', `/projects/${name}/schema`)).tasks[0].classes[0].attributes;
    const [made] = await eventually(attributes, (all) => all.length === 1);
    step('and one Save stores it', made.key === 'Paint_colour' && made.options.join() === 'red,blue', JSON.stringify(made));
    await eventually(() => page.locator('#schema-status').innerText(), (text) => /^Saved/.test(text));

    await page.getByLabel('Edit attribute Paint_colour of car').click();
    await form.locator('summary').click();
    await form.getByLabel('Required').check();
    await form.getByRole('button', { name: 'Save', exact: true }).click();
    await eventually(attributes, ([one]) => one.required);
    await settled(page);
    await page.getByLabel('Edit attribute Paint_colour of car').click();
    step('settings that are in use are not folded away', await form.getByLabel('Required').isVisible());
    await press(page, 'Escape');

    await page.getByLabel('Agreement weight for Boxes').or(page.getByLabel(/^Agreement weight for/)).first().fill('2');
    await press(page, 'Enter');
    await page.getByLabel('Add attribute to car').click();
    step('beside something unsaved the button says that it waits', await form.getByRole('button', { name: 'Add to the unsaved changes' }).count() === 1);
    await press(page, 'Escape');
});

await session('the menu of the settings', async () => {
    const name = await project('Menu');
    await page.setViewportSize({ width: 1440, height: 700 });
    await visit(page, `${BASE}/projects/${name}/settings`);
    const lit = () => page.locator('.vf-settings-nav a.is-active').allInnerTexts().then((all) => all.map((text) => text.trim()).join());
    step('the first section is marked at first', await lit() === 'General', await lit());
    for (const label of ['Classes', 'Annotation layout', 'Webhooks', 'Danger zone']) {
        const entry = page.locator('.vf-settings-nav a', { hasText: label });
        const before = await entry.boundingBox();
        await entry.click();
        await settled(page);
        const after = await entry.boundingBox();
        const under = await page.locator('.vf-settings-nav a:hover').innerText();
        step(`${label}: marked, and still under the pointer`, await eventually(lit, (text) => text === label) === label
            && Math.abs(after.y - before.y) < 1 && under.trim() === label, `${await lit()}, ${before.y} to ${after.y}, over ${under}`);
    }
    await page.mouse.move(900, 300);
    await page.mouse.wheel(0, -20000);
    step('scrolled back, the first one is', await eventually(lit, (text) => text === 'General') === 'General');
    await page.setViewportSize({ width: 1440, height: 900 });
});

await session('the first picture and the palette, by the keys', async () => {
    const name = await project('Keys');
    await page.evaluate(async (folder) => {
        const canvas = new OffscreenCanvas(64, 48);
        canvas.getContext('2d').fillRect(8, 8, 20, 20);
        const files = new FormData();
        files.append('files', new File([await canvas.convertToBlob({ type: 'image/png' })], 'one.png', { type: 'image/png' }));
        await fetch(`/api/v1/projects/${folder}/images`, { method: 'POST', body: files });
    }, name);
    await visit(page, `${BASE}/annotation/${name}`);
    await page.locator('#image-grid img').first().waitFor();
    await press(page, 'Tab');
    step('the first Tab offers to skip to the images', await page.evaluate(() => document.activeElement.textContent) === 'Skip to the images');
    await snap(page, 'skip-link');
    await press(page, 'Enter', 'Tab');
    step('and the next one is at the first of them', await page.evaluate(() => document.activeElement.closest('#image-grid') !== null && document.activeElement.id !== 'image-grid'));

    await press(page, 'Control+k');
    step('the palette opens over the images', await dialogOpen(page, '.vf-palette'));
    await snap(page, 'palette-grid');
    await axe(page, 'the palette over the images', '.vf-palette');
    await page.keyboard.type('With sugg');
    await press(page, 'Enter');
    step('and does what the bar does', await eventually(() => page.locator('#status-filter .is-active').innerText(), (text) => text.startsWith('With suggestions')).then(() => true));
});

await finish();
