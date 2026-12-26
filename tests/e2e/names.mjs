/**
 * Names that an address would read as something else: a class ".." is the
 * project itself, and "and/or" two parts of a path. Both are named in the body.
 * Nothing that is asked for here reaches the server: it is written down, and
 * answered in its place.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, RUN, call, finish, login, session, step } from './keyboard-lib.mjs';
import { settled, visit } from './waits.mjs';

const page = await login('pwuser');

for (const [what, odd] of [['as the folder above', '..'], ['with a slash', 'and/or']]) await session(`a class named ${what}`, async () => {
    const { name } = await call(page, 'POST', '/projects', { name: `Dots${odd.length}${RUN}`, upload_id: null, setup_type: 'Bounding Box', classes: ['car', 'van'] });
    const asked = [];
    await page.route(/\/api\/v1\/projects\//, async (route) => {
        const request = route.request();
        if (request.method() !== 'GET') {
            asked.push(`${request.method()} ${new URL(request.url()).pathname.replace(`/api/v1/projects/${name}`, '')} ${request.postData() ?? ''}`);
            return route.fulfill({ json: { changed: 0, dry_run: true, classes: ['car', odd] } });
        }
        // On the server it is "van".
        const response = await route.fetch();
        return route.fulfill({ response, body: (await response.text()).replaceAll('"van"', `"${odd}"`) });
    });
    await visit(page, `${BASE}/projects/${name}/settings`);
    const all = () => asked.splice(0).join();
    const row = page.locator(`#class-list [data-class="${odd}"]`);
    await row.waitFor();
    await row.getByLabel(`Delete ${odd}`).click();
    const sure = page.locator('dialog[open]');
    await sure.waitFor();
    let said = all();
    step('before it is deleted, the page asks what uses it', said === `POST /classes/delete ${JSON.stringify({ name: odd, delete_annotations: true, dry_run: true })}`, said);
    await sure.getByRole('button', { name: 'Delete' }).click();
    await settled(page);
    said = all();
    step('deleted, its name goes in the body', said === `POST /classes/delete ${JSON.stringify({ name: odd, delete_annotations: true })}`, said);
    await row.getByLabel(`Rename ${odd}`).fill('lorry');
    await row.getByLabel(`Rename ${odd}`).press('Enter');
    await settled(page);
    said = all();
    step('renamed as well', said === `POST /classes/rename ${JSON.stringify({ name: odd, new_name: 'lorry' })}`, said);
});

await finish();
