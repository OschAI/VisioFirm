/**
 * The image browser while its requests take their time, or fail: images of the
 * filter before stay out of this one's, a job is told by what was asked of
 * it, and what fails is said, with a way to try it again.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BASE, call, finish, login, problems, session, step } from './keyboard-lib.mjs';
import { sharedProject } from './late-lib.mjs';
import { eventually, hold, settled, visit } from './waits.mjs';

const page = await login('pwuser');
const FAILED = { status: 500, contentType: 'application/json', body: '{"error":{"code":"internal_error","message":"Not now."}}' };
const forgive = (text) => problems.splice(0, problems.length, ...problems.filter((problem) => !problem.includes(text)));
const names = () => page.locator('#image-grid .vb-cell:visible').evaluateAll((cells) => cells.map((cell) => cell.dataset.tip).join());
const matching = () => page.locator('#image-position').textContent();
const note = (text) => page.locator('.vf-note', { hasText: text });

async function open(title, images = ['a1.png', 'a2.png', 'b1.png']) {
    const name = await sharedProject(page, title, images);
    await look(name);
    return name;
}
async function look(name) {
    await visit(page, `${BASE}/annotation/${encodeURIComponent(name)}`);
    await page.locator('#image-grid .vb-cell').first().waitFor();
}
/** Search by name, until what is found is counted. */
async function search(text, count) {
    await page.fill('#image-search', text);
    await eventually(matching, (now) => now === `${count} images`);
}

await session('images asked for before another filter', async () => {
    await open('Filtered');
    const selecting = await hold(page, /\/images\/page\?.*limit=/, { times: 1 });
    await page.locator('#select-all-btn').evaluate((box) => box.click());
    await selecting.asked;
    await search('b1', 1);
    await selecting.release();
    const selected = await page.locator('#selection-count').innerText();
    step('"Select all" does not select the images of the filter before', selected === 'Select all', selected);

    await search('', 3);
    await page.click('#viewport-btn-grid');
    await eventually(matching, (now) => now === '1 / 3');
    const looking = await hold(page, /\/images\/position/, { times: 1 });
    await page.fill('#image-jump-input', 'b1.png');
    await page.press('#image-jump-input', 'Enter');
    await looking.asked;
    await page.click('#viewport-btn-annotation');
    await page.fill('#image-search', 'b');
    await page.locator('#matching-count', { hasText: '1 match' }).waitFor();
    await looking.release();
    const opened = await eventually(() => page.locator('.image-info-text').textContent(), (text) => text.startsWith('b1.png'));
    step('an image looked for is opened from its place in the filter in force', opened.startsWith('b1.png'), opened);
});

await session('rows asked for before another filter', async () => {
    const name = await open('Paged');
    const [model] = (await call(page, 'GET', `/projects/${encodeURIComponent(name)}/images/page?limit=1`)).items;
    const filterOf = (url) => url.searchParams.get('search') ?? 'all';
    // 700 images, by a server whose cursors, as the real one's, say where in the list of a filter to go on.
    await page.route(/\/images\/counts/, (route) => route.fulfill({ json: { total: 700, matching: 700, done: 0, pre_annotated: 0, unannotated: 700 } }));
    const rows = (url) => {
        const [from, at] = (url.searchParams.get('after') ?? `${filterOf(url)}:${url.searchParams.get('offset') ?? 0}`).split(':');
        const items = Array.from({ length: Math.min(200, 700 - Number(at)) }, (_, i) => ({ ...model, filename: `${from}-${Number(at) + i}.png` }));
        return { json: { items, next_cursor: `${from}:${Number(at) + 200}` } };
    };
    await page.route(/\/images\/page/, (route) => route.fulfill(rows(new URL(route.request().url()))));
    await look(name);
    await page.click('#list-toggle-btn');
    const scrollTo = (row) => page.locator('#image-grid').evaluate((grid, top) => { grid.scrollTop = top; }, row * 56);
    await scrollTo(250);
    await eventually(names, (now) => now.includes('all-250'));
    const counts = await hold(page, /\/images\/counts/, { times: 1 });
    const paging = await hold(page, /\/images\/page/, { times: 1 });
    await page.fill('#image-search', 'new');
    await counts.asked;
    await scrollTo(450);
    await paging.asked;
    await counts.release();
    await paging.release();
    await scrollTo(450);
    const shown = await eventually(names, (now) => now.includes('new-450'));
    step('they stay out of this one\'s', shown.includes('new-450') && !shown.includes('all-'), shown.slice(0, 80));
});

await session('images that cannot be asked for', async () => {
    const name = await open('Failing');
    await page.route(/\/images\/(page|position)|\/grid-view/, (route) => route.fulfill(FAILED));
    await page.locator('#select-all-btn').evaluate((box) => box.click());
    step('"Select all" says so', await eventually(() => note('Could not select the images').count()) === 1
        && !await page.locator('#select-all-btn').isChecked());
    await page.click('#viewport-btn-grid');
    await page.fill('#image-jump-input', 'b1.png');
    await page.press('#image-jump-input', 'Enter');
    step('so does the way to an image', await eventually(() => note('Could not look for b1.png').count()) === 1);
    await page.click('#viewport-btn-annotation');
    await page.click('#columns-btn');
    await page.locator('#per-row-more').click();
    const unsaved = note('Could not save your view of the images');
    step('and the view that is kept', await eventually(() => unsaved.count()) === 1);
    await page.unroute(/\/images\/(page|position)|\/grid-view/);
    await unsaved.getByText('Retry', { exact: true }).click();
    const kept = await eventually(() => call(page, 'GET', `/projects/${encodeURIComponent(name)}/grid-view`), (view) => view.per_row !== null);
    step('which is saved by trying again', kept.per_row !== null, JSON.stringify(kept));

    await page.route(/\/grid-view/, (route) => route.fulfill(FAILED));
    await look(name);
    const unread = note('Could not load your view of the images');
    step('a view that cannot be read says so', await eventually(() => unread.count()) === 1);
    await page.unroute(/\/grid-view/);
    await unread.getByText('Retry', { exact: true }).click();
    const cards = await eventually(() => page.locator('#per-row').textContent(), (text) => text === String(kept.per_row));
    step('and comes by trying again', cards === String(kept.per_row), cards);
    forgive('500');
});

await session('a bulk action, another one chosen meanwhile', async () => {
    const name = await open('Bulk');
    const panel = page.locator('#bulk-panel');
    const choose = (action) => panel.locator('select[aria-label="Bulk action"]').selectOption(action);
    await page.click('#bulk-btn');
    await choose('export');
    const formats = await panel.locator('select[aria-label="Export format"] option').allInnerTexts();
    step('the formats are those of boxes on pictures', formats.includes('CVAT_XML') && !formats.some((format) => /KITTI|VIDEO|MOT/.test(format)), formats.join());
    await choose('split');
    await panel.locator('input[aria-label="Split name"]').fill('val');
    const running = await hold(page, /\/jobs\//);
    await panel.locator('button', { hasText: 'Run' }).click();
    await running.asked;
    await page.click('#bulk-btn');
    await choose('flag');
    await running.release();
    const told = await eventually(() => page.locator('.vf-note__title').allInnerTexts().then((all) => all.join()), (text) => /images/.test(text) && !/·/.test(text));
    step('the note says what was done', told === '3 images set to val', told);

    await page.route(/\/images\/bulk/, (route) => route.fulfill(FAILED), { times: 1 });
    await choose('split');
    await panel.locator('input[aria-label="Split name"]').fill('test');
    await panel.locator('button', { hasText: 'Run' }).click();
    const refused = note('Could not start the bulk action');
    await refused.waitFor();
    await page.click('#bulk-btn');
    await choose('flag');
    await refused.getByText('Retry', { exact: true }).click();
    const splits = () => call(page, 'GET', `/projects/${encodeURIComponent(name)}/images/page?limit=5&split=test`).then(({ items }) => items.length);
    step('and trying again does the same once more', await eventually(splits, (count) => count === 3) === 3);
    forgive('500');
});

await session('the counts after an approval', async () => {
    const name = await open('Approved', ['a1.png', 'a2.png', 'a3.png', 'a4.png']);
    const counts = () => page.locator('.vb-filters [data-count]').evaluateAll((all) => all.map((one) => one.textContent).join());
    const asked = [];
    page.on('request', (request) => { if (/\/images\/counts/.test(request.url())) asked.push(request.url()); });
    await page.click('.vb-filters [data-status="unannotated"]');
    await eventually(matching, (now) => now === '4 images');
    await page.locator('#image-grid .vb-cell').first().click();
    await settled(page);
    asked.length = 0;
    // Three, faster than they can be counted one by one.
    for (const shown of ['a1.png', 'a2.png', 'a3.png']) {
        await page.locator(`#image-strip [data-tip="${shown}"]`).click();
        await eventually(() => page.locator('.image-info-text').textContent(), (text) => text.startsWith(shown));
        await page.click('#approve-btn');
    }
    const now = await eventually(counts, (all) => all === '4,3,0,1,4');
    step('the counts follow, without a click on a filter', now === '4,3,0,1,4', now);
    await settled(page);
    step('counted together, not one by one', asked.length < 3, `${asked.length} requests`);
    await page.click('#viewport-btn-annotation');
    step('the images of the filter stay where they are', (await names()) === 'a1.png,a2.png,a3.png,a4.png', await names());
    // The last one gets a box, saved as a draft.
    await page.locator('#image-grid .vb-cell[data-tip="a4.png"]').click();
    await settled(page);
    await page.locator('.class-tag-label').first().click();
    await page.click('#rect-mode');
    const at = await page.locator('#labeling-canvas').boundingBox();
    await page.mouse.move(at.x + at.width * 0.4, at.y + at.height * 0.4);
    await page.mouse.down();
    await page.mouse.move(at.x + at.width * 0.6, at.y + at.height * 0.6, { steps: 4 });
    await page.mouse.up();
    await page.keyboard.press('Control+s');
    const drawn = await eventually(counts, (all) => all === '4,4,0,0,4');
    step('an image with a draft counts as annotated too', drawn === '4,4,0,0,4', drawn);
    const stored = await call(page, 'GET', `/projects/${encodeURIComponent(name)}/images/counts`);
    step('as the server has them', stored.done === 4 && stored.unannotated === 0, JSON.stringify(stored));
});

await session('a job somebody else started for me', async () => {
    const name = (await open('Followed')).replaceAll(' ', '_');
    const job = (state) => ({
        id: 'job-asked', kind: 'preannotate', target: `preannotate:${name}`, state, progress: 50, detail: null, result: null,
        started_at: 1, eta_s: null, counts: null, error_code: null, incident: null,
    });
    let ended = false;
    await page.route(/\/api\/v1\/jobs$/, (route) => route.fulfill({ json: [job('running')] }));
    await page.route(/\/api\/v1\/jobs\/job-asked$/, (route) => route.fulfill({ json: ended
        ? { ...job('completed'), progress: 100, result: { processed: 3, skipped: 0, skipped_images: [], skipped_reasons: {}, predictions: 2 } }
        : job('running') }));
    // As the assistant's panel tells it of a tool that started one.
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: 'run_preannotation' } })));
    const card = page.locator('.vf-note[data-job="job-asked"]');
    await card.waitFor();
    step('the tray follows it', await card.count() === 1);
    const read = page.waitForRequest(/\/images\/counts/);
    ended = true;
    await note('Added 2 suggestions').waitFor();
    await read;
    step('and the images are read again when it ends', true);
    await page.unroute(/\/api\/v1\/jobs$/);
    await page.unroute(/\/api\/v1\/jobs\/job-asked$/);
});

await session('dialogs in a narrow window', async () => {
    const narrow = await open('Narrow');
    const inside = (selector, box) => page.locator(selector).last().evaluate((el, around) => {
        const [one, all] = [el, el.closest(around)].map((each) => each.getBoundingClientRect());
        return one.left >= all.left + 8 && one.right <= all.right - 8;
    }, box);
    await page.setViewportSize({ width: 420, height: 800 });
    await page.click('#export-btn');
    await page.locator('.format-card').first().click();
    await page.click('#next-export-button');
    await page.click('#enable-splitting');
    step('the shares of a split can be read', await page.locator('#train-ratio-value').evaluate((field) => field.clientWidth) >= 40);
    await page.keyboard.press('Escape');
    await visit(page, `${BASE}/dashboard/`);
    const card = page.locator('.project-card', { hasText: narrow });
    await card.locator('.menu-btn').click();
    await card.getByRole('menuitem', { name: 'Overview' }).click();
    await page.locator('#class-balance table').waitFor();
    step('the charts of the overview are one under the other', await page.evaluate(() => {
        const [first, second] = ['image-stats', 'annotations-per-image'].map((id) => document.getElementById(id).getBoundingClientRect());
        return second.top >= first.bottom;
    }));
    step('and its table scrolls in the dialog', await page.locator('#class-balance').evaluate((part) => {
        part.scrollLeft = part.scrollWidth;
        return part.querySelector('th:last-child').getBoundingClientRect().right <= part.getBoundingClientRect().right + 1;
    }));
    await visit(page, `${BASE}/projects/${narrow}/settings`);
    await page.click('#danger [data-action="archive"]');
    step('the text of a Danger zone dialog keeps off its edge', await inside('#danger-dialog-text', 'dialog') && await inside('#danger-confirm', 'dialog'));
    await page.click('#danger-cancel');
    await page.setViewportSize({ width: 1280, height: 720 });
});

await session('images like a text or an image', async () => {
    const name = await open('Alike', ['grey.png', 'blue.png', 'green.png']);
    const order = () => page.locator('#image-order').evaluate((select) =>
        `${select.selectedOptions[0].text}${[...select.options].some(({ text }) => text === 'Best match') ? ', of them Best match' : ''}`);
    const listed = async (first) => {
        const now = await eventually(names, (cells) => cells.startsWith(first) && cells.split(',').length === 3);
        return `${await order()}: ${now.split(',').map((cell) => cell.split('.')[0]).join(' ')}`;
    };
    step('no best match without a rule that says what it is', await order() === 'Oldest first', await order());
    const job = await call(page, 'POST', `/projects/${encodeURIComponent(name)}/similarity/index`);
    await eventually(() => call(page, 'GET', `/jobs/${job.id}`), ({ state }) => state === 'completed');
    const panel = page.locator('#filter-panel');
    const pick = async (nth, text) => {
        await panel.locator('.vb-fb__rule .vf-sel__btn').nth(nth).click();
        await page.locator('.vf-sel__pop:popover-open [role="option"]', { hasText: text }).click();
    };
    const apply = async (count) => {
        await panel.getByRole('button', { name: 'Apply filters' }).click();
        return eventually(matching, (now) => now === count);
    };
    await page.click('#filter-btn');
    await panel.locator('.vb-fb__add').click();
    await pick(0, 'Similarity');
    const least = panel.getByLabel('Minimum similarity', { exact: true });
    step('an example image has a least score', await least.inputValue() === '0.3');
    await pick(1, 'Text description');
    const many = panel.getByLabel('Number of images', { exact: true });
    step('a text has a number of images, and no least score', await many.inputValue() === '20' && await least.count() === 0);
    await panel.getByRole('textbox', { name: 'Text description' }).fill('something green');
    const all = await apply('3 images');
    step('a text finds images, whose scores are low', all === '3 images', all);
    const best = await listed('green');
    step('the best match comes first, and the sort says so', best.startsWith('Best match, of them Best match: green '), best);
    await page.locator('#image-grid .vb-cell').first().click();
    await eventually(matching, (now) => now === '1 / 3');
    await page.locator('body').press('ArrowRight');
    const second = await eventually(() => page.locator('.image-info-text').textContent(), (text) => !text.startsWith('green'));
    step('the next image in the editor is the next best', second.startsWith(best.split(' ').at(-2)), `${second} ${best}`);
    await page.click('#viewport-btn-annotation');
    const sortBy = async (text) => {
        await page.locator('.vb-order + .vf-sel__btn, .vf-sel:has(#image-order) .vf-sel__btn').first().click();
        await page.locator('.vf-sel__pop:popover-open').getByRole('option', { name: text, exact: true }).click();
    };
    await sortBy('Oldest first');
    const picked = await listed('grey');
    step('an order picked goes before it', picked === 'Oldest first, of them Best match: grey blue green', picked);
    await page.reload();
    const kept = await listed('grey');
    step('and is kept', kept === picked, kept);
    await sortBy('Best match');
    await listed('green');
    await page.reload();
    const again = await listed('green');
    step('the best match is kept too', again === best, again);

    await page.click('#filter-btn');
    await many.fill('1');
    await apply('1 images');
    const nearest = await eventually(names, (now) => now.startsWith('green.png') && !now.includes(','));
    step('the best one is the one it describes', nearest.startsWith('green.png'), nearest);
    const chips = await page.locator('#rule-chips').innerText();
    step('the chip says how many are kept', chips.includes('best 1'), chips);

    await page.click('#filter-btn');
    await many.fill('0');
    await panel.getByRole('button', { name: 'Apply filters' }).click();
    const problem = await panel.getByRole('alert').innerText();
    step('a number that cannot be is refused in words', problem.includes('1 to 10,000'), problem);
    await pick(1, 'Example image');
    await panel.getByRole('textbox', { name: 'Example image filename' }).fill('grey.png');
    await apply('1 images');
    const like = await eventually(names, (now) => now.startsWith('blue.png'));
    step('an example image finds those like it', like.startsWith('blue.png'), like);
    await page.click('#filter-btn');
    await panel.getByRole('button', { name: 'Clear' }).click();
    await apply('3 images');
    const plain = await listed('grey');
    step('without the rule the best match is gone from the sort', plain === 'Oldest first: grey blue green', plain);
});

await session('predictions accepted again from the note', async () => {
    await open('Accepted');
    const asked = [];
    page.on('request', (request) => { if (/\/predictions\/accept$/.test(request.url())) asked.push(request.postDataJSON().min_confidence); });
    const floor = page.locator('#confidence-threshold');
    const opening = () => page.locator('#ai-blind-trust').evaluate((button) => button.click());
    const set = (value) => floor.evaluate((field, to) => { field.value = to; field.dispatchEvent(new Event('input', { bubbles: true })); }, value);
    await opening();
    await set('0.9');
    const answer = await hold(page, /\/predictions\/accept$/, { answer: (route) => route.fulfill(FAILED), times: 1 });
    await page.click('#blind-trust-form button[type="submit"]');
    await answer.asked;
    await page.keyboard.press('Escape');
    await opening();
    await set('0.3');
    await answer.release();
    await note('Could not accept').getByRole('button', { name: 'Retry' }).click();
    await note('Accepted 0 suggestions').waitFor();
    step('Retry accepts what was asked for, not what the dialog says now', asked.join() === '0.9,0.9', asked.join());
    step('and leaves the dialog opened since', await floor.isVisible());
    forgive('500');
});

await finish();
