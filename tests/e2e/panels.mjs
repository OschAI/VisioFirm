/**
 * What stands around the picture in the image editor: the room it has, the
 * reason beside a picture that was sent back, the list of its objects, and the
 * picture named in the page's address.
 */
import { BASE, RUN, axe, call, chipSays, clearFocus, editor, finish, login, press, session, step } from './keyboard-lib.mjs';
import { sharedProject } from './late-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

const at = (project, more = '') => `${BASE}/annotation/${encodeURIComponent(project)}${more}`;
const api = (project) => `/projects/${encodeURIComponent(project)}`;
const card = (page, name) => page.locator('#image-grid .vb-cell', { hasText: name });
const inEditor = (page) => page.locator('#annotation-view').evaluate((view) => view.classList.contains('show'));
const inAddress = (page) => new URL(page.url()).searchParams.get('image');
const folded = (page) => page.locator('#side-panel').evaluate((panel) => panel.classList.contains('is-folded'));
const widthOf = (page) => page.locator('.image-container').evaluate((container) => container.clientWidth);
/** So many objects, no two of them at one place. */
const boxes = (count) => Array.from({ length: count }, (_, i) => ({ label: 'one', bbox: [10 + (i % 90) * 3, 10 + Math.floor(i / 90) * 3, 20, 20] }));
const write = (page, project, name, annotations) => call(page, 'PUT', `${api(project)}/images/${name}/annotations`, { annotations });

async function open(page, project, name) {
    await visit(page, at(project));
    await card(page, name).click();
    await eventually(async () => (await editor(page)).image === name);
    await settled(page);
}

/** How much of the window the picture takes, and whether all of it is there. */
const room = (page) => page.evaluate(async () => {
    const { viewport: v } = (await import('/dev/js/editor.js')).editor;
    const [, width, height] = /(\d+)×(\d+)/.exec(document.querySelector('.image-info-text').textContent).map(Number);
    const [across, down] = [width * v.zoom, height * v.zoom];
    return { share: across * down / (innerWidth * innerHeight), whole: v.x >= 0 && v.y >= 0 && v.x + across <= v.width - v.tools && v.y + down <= v.height };
});

async function drag(page, from, to) {
    const canvas = await page.locator('#labeling-canvas').boundingBox();
    const place = ([x, y]) => [canvas.x + canvas.width * x, canvas.y + canvas.height * y];
    await page.mouse.move(...place(from));
    await page.mouse.down();
    await page.mouse.move(...place(to), { steps: 6 });
    await page.mouse.up();
    await settled(page);
}

await session('the room of the picture', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Room', ['a.png', 'b.png']);
    await open(page, project, 'a.png');
    const first = await room(page);
    step('a 4:3 picture takes half of the window, and all of it shows', first.share > 0.5 && first.whole, JSON.stringify(first));
    step('the panel is folded: it has nothing to fill in', await folded(page));
    const width = await widthOf(page);
    await drag(page, [0.4, 0.4], [0.5, 0.6]);
    step('drawing moves nothing', (await editor(page)).labels.length === 1 && await widthOf(page) === width && (await room(page)).share === first.share);

    await press(page, 'Control+s');
    await chipSays(page);
    await page.click('#side-panel-fold');
    await settled(page);
    step('opened by hand, the picture is whole beside it', !await folded(page) && (await room(page)).whole);
    await visit(page, at(project));
    await card(page, 'b.png').click();
    await settled(page);
    step('and it is open the next time', !await folded(page));

    const attributes = await sharedProject(page, 'Filled', ['a.png']);
    await call(page, 'PUT', `${api(attributes)}/classes/one/schema`, { attributes: [{ key: 'colour', type: 'text' }] });
    const other = await login('pwuser');
    await open(other, attributes, 'a.png');
    step('it stands open where objects have something to fill in', !await folded(other));
    const beside = await widthOf(other);
    await drag(other, [0.4, 0.4], [0.5, 0.6]);
    step('so an object drawn there moves nothing, and shows its form', await widthOf(other) === beside
        && await other.locator('#pane-object .ma-attr[data-attr="colour"]').isVisible());
    await other.click('#side-panel-fold');
    await drag(other, [0.2, 0.2], [0.3, 0.3]);
    step('folded by hand, it stays so', await folded(other));

    const phone = await login('pwuser');
    await phone.setViewportSize({ width: 390, height: 844 });
    await open(phone, project, 'a.png');
    step('on a phone too the picture is whole', (await room(phone)).whole, JSON.stringify(await room(phone)));
    await phone.click('#side-panel-fold');
    await settled(phone);
    step('and with the panel open under it', (await room(phone)).whole && !await folded(phone), JSON.stringify(await room(phone)));
});

await session('sent back, with the reason', async () => {
    const owner = await login('pwuser');
    const mate = await login('mate');
    const project = await sharedProject(owner, 'Back', ['a.png', 'b.png', 'c.png']);
    const [org] = (await call(owner, 'GET', '/orgs')).filter(({ name }) => name === `Back Lab ${RUN}`);
    await call(owner, 'PUT', `/orgs/${org.slug}/members`, { username: 'mate', role: 'editor' });
    await call(owner, 'PATCH', `${api(project)}/settings`, { workflow: { review: 'all' } });
    const sendBack = (name, comment) => call(owner, 'POST', `${api(project)}/images/${name}/review`, { decision: 'reject', comment, category: 'wrong_class' });
    for (const name of ['a.png', 'b.png']) await write(mate, project, name, boxes(1));
    await call(mate, 'POST', `${api(project)}/images/a.png/comments`, { body: 'An older remark' });
    await sendBack('a.png', 'This is a mirror');

    await open(mate, project, 'a.png');
    const reason = mate.locator('.wf-reason');
    step('a picture that was sent back opens with the reason', await reason.isVisible() && /This is a mirror/.test(await reason.innerText()));
    step('before the other comments', /^\s*Sent back/i.test(await mate.locator('#comment-list').innerText()));
    step('and it is whole beside it', (await room(mate)).whole);
    await axe(mate, 'the reason', '#side-panel');
    await press(mate, 'ArrowRight');
    await eventually(async () => (await editor(mate)).image === 'b.png');
    await settled(mate);
    step('the next picture has its room back', await folded(mate) && !await reason.isVisible());

    // Sent back after the list was read.
    await mate.click('#viewport-btn-annotation');
    await settled(mate);
    await sendBack('b.png', 'One is missing');
    await card(mate, 'b.png').click();
    step('one sent back meanwhile says why too', /One is missing/.test(await eventually(() => reason.innerText().catch(() => ''), Boolean)));

    await write(mate, project, 'a.png', boxes(2));
    await visit(owner, at(project));
    const reviews = owner.locator('[data-queue-count="review"]');
    step('the review queue has it', await eventually(() => reviews.textContent(), (text) => text === '1') === '1', await reviews.textContent());
    await owner.locator('#status-filter [data-queue="review"]').click();
    await settled(owner);
    await card(owner, 'a.png').click();
    await settled(owner);
    await owner.locator('#approve-btn').click();
    await owner.locator('.vf-note', { hasText: 'Your queue is empty' }).waitFor();
    const stage = owner.locator('#task-chips [data-stage]');
    step('after the last approval the header says so', await eventually(() => stage.textContent(), (text) => text === 'Done') === 'Done', await stage.textContent());
    step('and the queue is counted anew', await eventually(() => reviews.textContent(), (text) => text === '0') === '0', await reviews.textContent());
    await owner.click('#viewport-btn-annotation');
    await owner.locator('#status-filter [data-status="all"]:not([data-queue])').click();
    await settled(owner);
    const unit = (name) => card(owner, name).locator('[data-col="issues"]').getAttribute('data-unit');
    step('a card says "1 issue"', await unit('a.png') === 'issue', await unit('a.png'));
});

await session('the list of objects', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Listed', ['a.png', 'many.png']);
    await write(page, project, 'a.png', boxes(3));
    await write(page, project, 'many.png', boxes(5000));
    await open(page, project, 'a.png');
    const rows = page.locator('.ma-row:not([hidden])');
    const row = (index) => page.locator(`.ma-row[data-index="${index}"]`);
    const seen = () => page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        return g.annotations.map((a) => [g.isVisible(a), g.isPickable(a)].join());
    });
    await page.locator('.ma-rail-btn[data-pane="object"]').click();
    await settled(page);
    step('it names each object', (await rows.allInnerTexts()).map((text) => text.replace(/\s+/g, ' ').trim()).join() === 'one #1,one #2,one #3',
        (await rows.allInnerTexts()).join('|'));
    await axe(page, 'the list of objects', '#pane-object');
    const picked = () => page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        return g.annotations.indexOf(g.selected);
    });
    await row(1).locator('.ma-row__name').click();
    step('a click picks it', await picked() === 1 && await row(1).evaluate((element) => element.classList.contains('is-picked')));
    await press(page, 'ArrowDown');
    await press(page, 'Enter');
    step('the arrow keys and Enter too', await picked() === 2, String(await picked()));

    await row(2).locator('[data-mark="locked"]').click();
    await settled(page);
    step('a locked one is let go of, and cannot be picked', await picked() === -1 && (await seen())[2] === 'true,false', (await seen()).join('|'));
    await row(2).locator('.ma-row__name').click({ force: true });
    step('not from the list either', await picked() === -1);
    await row(0).locator('[data-mark="hidden"]').click();
    await settled(page);
    step('a hidden one does not show', (await seen())[0] === 'false,false');
    await clearFocus(page);
    await row(1).locator('.ma-row__name').click();
    await press(page, 'Delete');
    await settled(page);
    await press(page, 'Control+z');
    await settled(page);
    step('both hold through an edit and its undo', (await seen()).join('|') === 'false,false|true,true|true,false', (await seen()).join('|'));
    await row(0).locator('[data-mark="hidden"]').click();
    await row(2).locator('[data-mark="locked"]').click();
    await settled(page);
    step('and are taken back', (await seen()).every((one) => one === 'true,true'));

    await page.locator('#image-strip .vb-cell').nth(1).click();
    await eventually(async () => (await editor(page)).labels.length === 5000);
    await settled(page);
    step('of thousands only the rows on screen exist', await page.locator('.ma-row').count() < 60, String(await page.locator('.ma-row').count()));
    await row(0).locator('.ma-row__name').focus();
    await press(page, 'End', 'Enter');
    step('and the keys reach the last', await picked() === 4999, String(await picked()));
    // In the page, by its clock: what the list costs one frame in which an object is dragged.
    const spent = await page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        const marks = [];
        const list = document.querySelector('.ma-rows');
        new MutationObserver((changes) => marks.push(...changes)).observe(list, { subtree: true, childList: true, attributes: true, characterData: true });
        const canvas = document.getElementById('labeling-canvas');
        const { left, top } = canvas.getBoundingClientRect();
        document.getElementById('select-mode').click();
        const { x, y } = g.toCanvasCoords(20, 20);
        const send = (type, by) => canvas.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientX: left + x + by, clientY: top + y }));
        send('mousedown', 0);
        send('mousemove', 1);
        await new Promise((next) => { requestAnimationFrame(() => requestAnimationFrame(next)); });
        marks.length = 0;
        for (let i = 2; i < 12; i++) {
            send('mousemove', i);
            await new Promise((next) => { requestAnimationFrame(next); });
        }
        send('mouseup', 12);
        return marks.length;
    });
    step('a drag leaves the list alone', spent === 0, `${spent} changes`);
});

await session('the picture in the address', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Linked', ['a.png', 'b.png', 'c.png']);
    await open(page, project, 'b.png');
    const shown = async () => ((await inEditor(page)) ? (await editor(page)).image : 'the grid');
    step('the address names the picture', inAddress(page) === 'b.png', page.url());
    await page.reload();
    await settled(page);
    step('a reload opens it', await shown() === 'b.png' && await page.locator('#image-position').innerText() === '2 / 3');
    await press(page, 'ArrowRight');
    await eventually(shown, (name) => name === 'c.png');
    await settled(page);
    step('the next one takes its place', inAddress(page) === 'c.png', page.url());
    await page.click('#viewport-btn-annotation');
    step('the grid names none', inAddress(page) === null, page.url());
    await page.goBack();
    step('Back comes back to it', await eventually(shown, (name) => name === 'c.png') === 'c.png');
    await settled(page);
    await page.goForward();
    step('and Forward to the grid', await eventually(shown, (name) => name === 'the grid') === 'the grid' && inAddress(page) === null);

    // A link opened by somebody whose filter, or none, leaves the picture out.
    await write(page, project, 'b.png', boxes(1));
    await visit(page, at(project, '?status=unannotated&image=b.png'));
    step('one that the filter leaves out opens all the same', await shown() === 'b.png' && await page.locator('#image-position').innerText() === '2 / 3',
        `${await shown()} ${await page.locator('#image-position').innerText()}`);
    await visit(page, at(project, '?image=gone.png'));
    step('one that is gone says so, over the grid', await shown() === 'the grid' && inAddress(page) === null
        && await page.locator('.vf-note', { hasText: 'gone.png is not in this project' }).count() === 1, await shown());
});

await session('the keys of a Mac', async () => {
    const page = await login('pwuser');
    const project = await sharedProject(page, 'Mac', ['a.png']);
    const tip = () => page.locator('.shortcuts-list .shortcut-item', { hasText: 'Undo' }).first().locator('.vf-kbd').first().textContent();
    for (const [platform, key] of [['MacIntel', 'Cmd'], ['Linux x86_64', 'Ctrl']]) {
        await page.addInitScript((name) => Object.defineProperty(Navigator.prototype, 'platform', { get: () => name, configurable: true }), platform);
        await open(page, project, 'a.png');
        step(`${platform}: ${key}`, await tip() === key, await tip());
    }
});

await finish();
