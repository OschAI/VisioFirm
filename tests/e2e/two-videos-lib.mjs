/** What the suites of two people on one video share: their pages, the server's frames, and the question about a save. */
import { RUN, call, chip, login, openVideo, press, problems } from './keyboard-lib.mjs';
import { drag, onPicture, state, videoProject } from './video-lib.mjs';
import { eventually, holdAnswer, settled } from './waits.mjs';

export const page = await login('pwuser');
export const mate = await login('outsider');
export const { slug: org } = await call(page, 'POST', '/orgs', { name: `Frames ${RUN}` });
await call(page, 'PUT', `/orgs/${org}/members`, { username: 'outsider', role: 'editor' });
// These suites say when each of the two saves.
for (const who of [page, mate]) await call(who, 'PATCH', '/me/preferences', { autosave: false });
export const told = JSON.stringify;
export const FRAMES = '**/frames/*/annotations';

export const question = (who) => who.locator('.vf-note', { hasText: /Not saved: .* changed / });
export const answer = async (who, name) => {
    await question(who).getByRole('button', { name }).click();
    await settled(who);
};
/** Forget what the browser logs of the saves refused and lost here. */
export const expected = (from) => problems.splice(from, problems.length, ...problems.slice(from).filter((text) => !/4[12]2|DISCONNECTED|FAILED|Could not/.test(text)));

export const at = ({ name, id }) => `/projects/${name}/videos/${id}`;
export const box = (x, y, more = {}) => ({ type: 'rect', label: 'box', bbox: [x, y, 60, 30], ...more });
/** What the server has on a frame: "20,170 120,170". */
export const stored = async (project, frame) => {
    const on = (await call(page, 'GET', `${at(project)}/annotations`))[frame];
    return on ? [...on.annotations, ...on.predictions].map(({ bbox: [x, y] }) => [x, y].map(Math.round).join()).sort().join(' ') : '';
};
export const has = async (project, frame, wanted) => {
    const now = await eventually(() => stored(project, frame), (all) => all === wanted);
    return [now === wanted, now];
};
/** What a colleague's page or program stores, whatever is there. */
export const put = (project, frame, ...boxes) => call(mate, 'PUT', `${at(project)}/frames/${frame}/annotations`, { annotations: boxes, draft: true });
export const boxes = async (who) => (await state(who)).boxes.map((each) => each.split(',').slice(0, 2).join()).sort().join(' ');

export const draw = async (who, x, y) => {
    await press(who, 'r');
    if (await who.evaluate(async () => (await import('/dev/js/video.js')).editor.className) === null) await press(who, '1');
    await drag(who, [x, y], [x + 60, y + 30]);
    await who.mouse.up();
};
export const goTo = async (who, frame) => {
    await who.fill('#frame-input', String(frame));
    await who.press('#frame-input', 'Enter');
    await who.locator('#frame-input').blur();
    await settled(who);
};
/** Save, and wait until it is through or refused. */
export const save = async (who) => {
    await press(who, 'Control+s');
    await settled(who);
};
/** How many questions about a save there are, once the page has nothing left to do. */
export const asks = async (who) => {
    await settled(who);
    return question(who).count();
};
/** What the page does as soon as it hears that there is a network again: the saves that failed are made again. */
export const online = async (who) => {
    await who.evaluate(() => window.dispatchEvent(new Event('online')));
    await settled(who);
};
/** The server does it, and the page never hears of that. */
export const lost = async (route) => {
    await route.fetch();
    await route.abort('internetdisconnected');
};
export const quiet = async (who) => /aved/.test(await chip(who)) && !/^Not/.test(await chip(who)) && await question(who).count() === 0;

export const VALUES = '**/tracks/*/attributes';
export const ACCEPT = '**/predictions/accept';
export const DELETE = '**/annotations/delete';
export const LISTED = '**/videos/*/annotations';
export const TRACKS = '**/videos/*/tracks';
/** The answer to the next such request waits: the server has done it by `asked`, and the page hears of it with `release()`. */
export const slow = (pattern) => holdAnswer(page, pattern, { times: 1 });

/** A video with a tracked box on its first two frames, which has a value of its own on each. */
export async function posed(name) {
    const project = await videoProject(page, name, { org });
    const doc = await call(page, 'GET', `/projects/${project.name}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'pose', type: 'text', scope: 'frame' }];
    await call(page, 'PUT', `/projects/${project.name}/schema`, { document: doc });
    const { id: track_id } = await call(page, 'POST', `${at(project)}/tracks`, { label: 'box' });
    for (const frame of [0, 1]) await put(project, frame, box(20, 170, { track_id }));
    await openVideo(page, project.name);
    return project;
}
export async function setPose(value) {
    await press(page, 'v');
    await page.mouse.click(...await onPicture(page, 50, 185));
    const field = page.locator('#video-object-panel').getByLabel(/pose/i).first();
    await field.fill(value);
    await field.blur();
}

/** Have the page read the annotations again, as when the assistant changed some. */
export const readAgain = () => page.evaluate(() => window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: 'undo' } })));
/** The server is read as it is now, and its answer held back. */
export async function oldAnswer(pattern = LISTED) {
    const read = await holdAnswer(page, pattern, { method: 'GET', times: 1 });
    await readAgain();
    await read.asked;
    return read;
}
