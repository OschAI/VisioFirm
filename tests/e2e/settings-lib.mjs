/** What the suites of the project's settings page share: a project whose settings are open, and answers that fail. */
import { BASE, RUN, call, login, problems } from './keyboard-lib.mjs';
import { visit } from './waits.mjs';

export const page = await login('pwuser');
export const FAILED = { status: 500, contentType: 'application/json', body: '{"error":{"code":"internal_error","message":"Not now."}}' };
export const PATHS = { settings: /\/api\/v1\/projects\/[^/]+\/settings$/, schema: /\/api\/v1\/projects\/[^/]+\/schema$/ };

/** A project with two tasks, `box` (car, van) and `point` (gate), and an item field; its settings open. */
export async function open(title, { loaded = true } = {}) {
    const name = `${title}${RUN}`;
    const made = await call(page, 'POST', '/projects', { name, upload_id: null, setup_type: 'Multi-task', tasks: [
        { key: 'box', name: 'Boxes', type: 'box', classes: ['car', 'van'] }, { key: 'point', name: 'Points', type: 'point', classes: ['gate'] }] });
    if (!made.name) throw new Error(JSON.stringify(made));
    const document = await call(page, 'GET', `/projects/${name}/schema`);
    await call(page, 'PUT', `/projects/${name}/schema`, { document: { ...document, version: undefined, fields: [{ key: 'site', type: 'text' }] } });
    if (loaded) await look(name);
    return name;
}
export async function look(name) {
    await visit(page, `${BASE}/projects/${name}/settings`);
    await page.locator('#fields-outline [data-class="car"]').waitFor();
}

export const width = (cls) => page.locator(`#layout-classes input[aria-label="${cls} line width"]`);
/** The answers asked to fail, or to be confirmed, are no problem of the page. */
export const forgive = (statusCode) => problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes(statusCode)));
