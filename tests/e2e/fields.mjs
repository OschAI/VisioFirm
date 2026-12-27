/**
 * Item fields at work: fields, columns, tags and validation in the image
 * editor, the Compare per-task and per-field tables, and custom grid columns
 * (sort, filter, column picker).
 */
import { BASE, PROJECT, axe, call, drivingScenes, login, page, readAttr, readText, run, snap, step } from './fields-lib.mjs';
import { eventually, holdAnswer, settled, visit } from './waits.mjs';

await run(async () => {
    const [img1, img2] = await drivingScenes();
    // Beside the template's own: a field shown under a condition, tags for the bottom bar, and more columns.
    let schema = (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body;
    schema.fields.push({ key: 'night_note', type: 'text', show_if: { field: 'time_of_day', equals: 'night' } },
        { key: 'scene_tags', type: 'choice', options: ['indoor', 'outdoor'], group: 'Tags' });
    schema.columns.find(({ key }) => key === 'vehicles').show_in_editor = true;
    schema.columns.push({ key: 'camera', name: 'Camera', source: { type: 'meta', meta: 'camera' }, format: 'text' },
        { key: 'weather', name: 'Weather', source: { type: 'field', field: 'weather' }, format: 'choice', show_in_editor: true });
    const changed = await call(page, 'PUT', `/projects/${PROJECT}/schema`, { document: schema, confirm: true });
    step('its fields and columns are added to', changed.status === 200, JSON.stringify(changed.body).slice(0, 300));

    // ------------------------------------------------------ editor fields
    await visit(page, `${BASE}/annotation/${PROJECT}`);
    await page.locator(`#image-grid .vb-cell[data-tip="${img1.filename}"]`).click();
    await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.url),
        (key) => key?.endsWith(img1.filename));
    await page.locator('#rail-fields').waitFor({ state: 'visible' });
    await page.locator('#rail-fields').click();
    await settled(page);
    const colText = await page.locator('#pane-fields').innerText();
    const colLower = colText.toLowerCase();
    step('the side panel shows editor columns and fields',
        colLower.includes('columns shown in the editor') && colText.includes('Vehicles')
        && colText.includes('Time of day') && colText.includes('Weather')
        && await page.locator('.ma-field[data-field="time_of_day"]').count() === 1,
        colText.replace(/\s+/g, ' ').slice(0, 100));
    // Edit a field-backed column in the Columns section.
    await page.locator('.ma-col[data-column="time_of_day"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^day$/ }).click();
    await page.locator('.ma-field[data-field="road_type"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: 'urban' }).click();
    // Tags in the bottom bar.
    await page.locator('#tag-bar .tag-chip[data-value="outdoor"]').click();
    step('a Tags choice field appears in the bottom bar', await page.locator('#tag-bar').isVisible());
    // Draw an object: the live count column updates as objects are drawn.
    const canvas = await page.locator('#labeling-canvas').boundingBox();
    await page.mouse.move(canvas.x + canvas.width * 0.3, canvas.y + canvas.height * 0.3);
    await page.mouse.down();
    await page.mouse.move(canvas.x + canvas.width * 0.5, canvas.y + canvas.height * 0.55, { steps: 8 });
    await page.mouse.up();
    const liveCount = await eventually(() => page.locator('.ma-col[data-column="vehicles"] .ma-col__value').textContent(), (t) => t.trim() === '1');
    step('computed columns update live as objects are drawn', liveCount.trim() === '1', liveCount);
    await page.locator('#rail-fields').click();
    await snap('fields-editor-fields', page.locator('#side-panel'));
    await axe('the editor fields pane', '#side-panel');
    // Approve saves the response values with the annotation.
    await page.locator('#approve-btn').click();
    const response1 = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/items/${img1.id}/response?set=0`)).body,
        (body) => body?.values?.time_of_day === 'day');
    step('Approve saves the item fields alongside the annotation',
        response1.values.time_of_day === 'day' && response1.values.road_type === 'urban'
        && (response1.values.scene_tags === 'outdoor'
            || (Array.isArray(response1.values.scene_tags) && response1.values.scene_tags.includes('outdoor'))),
        JSON.stringify(response1?.values));
    await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/images/page?limit=20`)).body,
        (body) => body?.items?.some((item) => item.filename === img1.filename && item.annotated));

    // Conditional visibility and blocking validation on the second image.
    await page.locator('#viewport-btn-annotation').click();
    await page.waitForSelector('#grid-view:not(.hide)');
    await page.locator(`#image-grid .vb-cell[data-tip="${img2.filename}"]`).click();
    await eventually(() => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.url),
        (key) => key?.endsWith(img2.filename));
    await settled(page);
    await page.locator('#rail-fields').click();
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('field issue'));
    step('the validation chip flags a missing required field',
        (await page.locator('[data-validation-chip]').textContent()).includes('1 field issue')
        && await page.locator('.ma-field[data-field="time_of_day"].is-missing').count() === 1,
        await page.locator('[data-validation-chip]').textContent());
    step('a conditional field is hidden until its show_if matches',
        await page.locator('.ma-field[data-field="night_note"]').isHidden());
    await page.locator('#approve-btn').click();
    await page.locator('.vf-note', { hasText: 'Fix the fields before approving' }).waitFor();
    const beforeValue = (await call(page, 'GET', `/projects/${PROJECT}/items/${img2.id}/response?set=0`)).body;
    step('blocking validation stops Approve', beforeValue.values.time_of_day === undefined);
    // The draft is stored, and its answer is still on its way when Approve is pressed.
    const draft = await holdAnswer(page, /\/response\?.*draft=true/);
    await page.locator('.ma-field[data-field="time_of_day"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^night$/ }).click();
    step('a show_if field appears when its condition matches',
        await eventually(() => page.locator('.ma-field[data-field="night_note"]').isVisible(), (on) => on));
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('All required fields set'));
    await draft.asked;
    const final = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().includes('/response?') && r.url().includes('draft=false'));
    await page.locator('#approve-btn').click();
    await settled(page);
    await draft.release();
    step('Approve waits for a draft of the fields that is still being saved', (await final).status() === 200, String((await final).status()));
    const response2 = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/items/${img2.id}/response?set=0`)).body,
        (body) => body?.values?.time_of_day === 'night');
    step('fixing the field lets Approve save the item', response2.values.time_of_day === 'night');

    // -------------------------------------------------------------- Compare
    const mate = await login('mate');
    const mateSet = (await call(mate, 'POST', `/projects/${PROJECT}/images/${img1.filename}/sets`, { start: 'blank' })).body;
    await call(mate, 'PUT', `/projects/${PROJECT}/sets/${mateSet.id}/annotations`, {
        annotations: [{ label: 'car', bbox: [100, 110, 150, 150] }], submit: true,
    });
    await call(mate, 'PUT', `/projects/${PROJECT}/items/${img1.id}/response?set=${mateSet.id}`, {
        values: { time_of_day: 'dusk', road_type: 'urban' },
    });
    const ownerSet = (await call(page, 'POST', `/projects/${PROJECT}/images/${img1.filename}/sets`, { start: 'blank' })).body;
    await call(page, 'PUT', `/projects/${PROJECT}/sets/${ownerSet.id}/annotations`, {
        annotations: [{ label: 'car', bbox: [101, 110, 150, 150] }], submit: true,
    });
    await call(page, 'PUT', `/projects/${PROJECT}/items/${img1.id}/response?set=${ownerSet.id}`, {
        values: { time_of_day: 'day', road_type: 'urban' },
    });
    await visit(page, `${BASE}/annotation/${PROJECT}`);
    await page.locator(`#image-grid .vb-cell[data-tip="${img1.filename}"]`).click();
    await page.waitForSelector('#annotation-tabs .ma-tab');
    await settled(page);
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
    await page.waitForSelector('#compare-panel:not([hidden]) .ma-cmp-fields tbody tr');
    await settled(page);
    const taskRows = await page.locator('.ma-cmp-tasks tbody tr').count();
    const fieldText = await page.locator('.ma-cmp-fields').innerText();
    step('Compare adds a table of the fields, and none of the tasks where there is one',
        taskRows === 0 && fieldText.includes('time_of_day') && fieldText.includes('day') && fieldText.includes('dusk'),
        fieldText.slice(0, 120));
    const todRow = await page.locator('.ma-cmp-fields tr[data-field="time_of_day"]').innerText();
    const roadRow = await page.locator('.ma-cmp-fields tr[data-field="road_type"]').innerText();
    step('Compare shows field agreement by type (choice exact)',
        todRow.includes('day') && todRow.includes('dusk') && /0%/.test(todRow) && /100%/.test(roadRow),
        `${todRow} | ${roadRow}`);
    const twoTasks = /\/compare/;
    await page.route(twoTasks, async (route) => {
        const response = await route.fetch();
        const compared = await response.json();
        compared.tasks.push({ ...compared.tasks[0], task: 'signs', agreement: 0.5 });
        await route.fulfill({ response, json: compared });
    });
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Final' }).click();
    await settled(page);
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
    const signs = await page.locator('.ma-cmp-tasks tr[data-task="signs"]').innerText();
    step('of several tasks, a table has the agreement on each', signs.includes('50%'), signs);
    await page.unroute(twoTasks);
    await snap('fields-compare-tables', page.locator('#compare-panel'));
    await axe('the Compare tables', '#compare-panel');
    await mate.context().close();

    // ----------------------------------------------------- grid custom columns
    // Add a date field/column and values to check the W4 date range filter.
    schema = (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body;
    // The picker's Today is the local day, which UTC is behind or ahead of for part of each day.
    const todayIso = new Date().toLocaleDateString('sv-SE');
    schema.fields.push({ key: 'capture_date', type: 'date' });
    schema.columns.push({
        key: 'capture_date', name: 'Capture date', source: { type: 'field', field: 'capture_date' },
        format: 'date', sortable: true, filterable: true, show_in_grid: true, show_in_editor: false,
    });
    await call(page, 'PUT', `/projects/${PROJECT}/schema`, { document: schema, confirm: true });
    const r1 = (await call(page, 'GET', `/projects/${PROJECT}/items/${img1.id}/response?set=0`)).body;
    await call(page, 'PUT', `/projects/${PROJECT}/items/${img1.id}/response?set=0`, {
        values: { ...r1.values, capture_date: todayIso, scene_tags: 'indoor' },
    });
    const r2 = (await call(page, 'GET', `/projects/${PROJECT}/items/${img2.id}/response?set=0`)).body;
    await call(page, 'PUT', `/projects/${PROJECT}/items/${img2.id}/response?set=0`, {
        values: { ...r2.values, capture_date: '2020-01-01' },
    });

    await visit(page, `${BASE}/annotation/${PROJECT}`);
    await page.click('#list-toggle-btn');
    await eventually(() => page.locator('#image-grid-head [data-col="vehicles"]').count(), (n) => n === 1);
    const headText = (await page.locator('#image-grid-head').innerText()).toLowerCase();
    step('custom columns join the grid header',
        headText.includes('vehicles') && headText.includes('pedestrians') && headText.includes('weather')
        && headText.includes('camera') && headText.includes('capture date'), headText.replace(/\s+/g, ' ').slice(0, 120));
    const answered = page.locator(`#image-grid .vb-cell[data-tip="${img1.filename}"]`);
    const tags = await answered.locator('[data-col="tags"] .vb-chip--tag').allTextContents();
    const day = await answered.locator('[data-col="time_of_day"] .vb-chip--tag').allTextContents();
    step('the answers to choice fields are tags: in a column of their own, or in Tags',
        tags.includes('indoor') && !tags.includes('day') && day.join() === 'day', `${tags} | ${day}`);
    await page.click('#columns-btn');
    const menuText = (await page.locator('#columns-list').innerText()).toLowerCase();
    step('the column picker has a Custom section with the N of 10 counter',
        menuText.includes('built-in') && /custom\s*·\s*6 of 10/.test(menuText), menuText.replace(/\s+/g, ' ').slice(0, 140));
    await page.click('#columns-btn');
    // Sort by Vehicles: the image with the drawn box, first before, comes later upwards and first downwards.
    const firstShown = () => readAttr('#image-grid .vb-cell', 'data-tip');
    const vehicles = page.locator('#image-grid-head [data-col="vehicles"] .vb-head__sort');
    await vehicles.click();
    const upwards = await eventually(firstShown, (name) => name && name !== img1.filename);
    await vehicles.click();
    const downwards = await eventually(firstShown, (name) => name === img1.filename);
    const title = await vehicles.innerText();
    step('clicking a custom column header sorts by it',
        upwards !== img1.filename && downwards === img1.filename && title.includes('↓'), `${upwards}, ${downwards}, ${title}`);
    // Numeric range filter.
    await page.locator('#image-grid-head [data-col="vehicles"] .vb-head__filter').click();
    let filterPop = page.locator('.vb-filter-pop');
    await filterPop.locator('input[aria-label="Vehicles minimum"]').fill('1');
    await filterPop.locator('input[aria-label="Vehicles minimum"]').press('Tab');
    await filterPop.locator('button', { hasText: 'Apply' }).click();
    const chipText = await eventually(() => readText('.vb-filter-chip'), (text) => text.includes('Vehicles'));
    const matching = await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('a numeric range filter filters the grid and counts', matching.trim() === '1' && chipText.includes('Vehicles'), `${matching}|${chipText}`);
    await page.locator('.vb-filter-chip button').click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '3');
    // Choice chips filter (Time of day = day).
    await page.locator('#image-grid-head [data-col="time_of_day"] .vb-head__filter').click();
    filterPop = page.locator('.vb-filter-pop');
    await filterPop.waitFor({ state: 'visible' });
    await filterPop.locator('.vb-filter__chip[data-value="day"]').click();
    await filterPop.locator('button', { hasText: 'Apply' }).click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('choice chips filter the grid', (await readText('[data-count="matching"]')).trim() === '1');
    await page.locator('.vb-filter-chip button').click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '3');
    // Date range filter with the W4 date range picker.
    await page.locator('#image-grid-head [data-col="capture_date"] .vb-head__filter').click();
    filterPop = page.locator('.vb-filter-pop');
    await filterPop.locator('.vf-date .vf-sel__btn').click();
    await page.locator('.vf-date__pop button', { hasText: 'Today' }).click();
    await filterPop.locator('button', { hasText: 'Apply' }).click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '1');
    step('the W4 date range filter filters date columns', (await readText('[data-count="matching"]')).trim() === '1');
    await page.locator('.vb-filter-chip button').click();
    await eventually(() => readText('[data-count="matching"]'), (text) => text.trim() === '3');
    await page.locator('#image-grid').evaluate((el) => { el.scrollLeft = 0; });
    await snap('fields-grid-custom-columns');
    await axe('the grid with custom columns', '#grid-view');
    // Column visibility is saved in the per-user view.
    await page.click('#columns-btn');
    await page.locator('#columns-list input[data-key="weather"]').uncheck();
    await settled(page);
    const savedView = (await call(page, 'GET', `/projects/${PROJECT}/grid-view`)).body;
    step('a custom column can be hidden and the view is saved',
        !savedView.columns.includes('weather') && savedView.columns.includes('vehicles'),
        savedView.columns.join(',').slice(0, 80));
    await page.click('#columns-reset');
});
