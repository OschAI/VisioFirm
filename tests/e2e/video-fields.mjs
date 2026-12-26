/**
 * Item fields, events and segments in the video editor's timeline, on the
 * seeded FieldsVideo (the pack-picks template on a clip with metadata).
 */
import { BASE, axe, call, fillStepper, page, run, snap, step } from './fields-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

await run(async () => {
    const videoId = (await call(page, 'GET', '/projects/FieldsVideo/videos')).body[0].id;
    await call(page, 'PUT', `/projects/FieldsVideo/items/${videoId}/response?set=0&draft=true`, {
        values: {}, events: [], segments: [],
    });
    await visit(page, `${BASE}/annotation/FieldsVideo`);
    await eventually(() => page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        return editor.fields;
    }), (n) => n >= 4);
    await page.locator('#video-fields-panel:not([hidden])').waitFor();
    await settled(page);
    const videoFieldsText = await page.locator('#video-fields-panel').innerText();
    step('the video editor shows the template fields and the metadata default',
        videoFieldsText.includes('Pick status') && videoFieldsText.includes('Cases placed')
        && videoFieldsText.includes('Device')
        && (await page.locator('.ma-field[data-field="device"] input').inputValue()) === 'TC52',
        videoFieldsText.replace(/\s+/g, ' ').slice(0, 110));
    await axe('the video fields panel', '.vv-sidebar');
    // M marks an event at frame 0.
    await page.locator('#video-canvas').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('m');
    await page.locator('#timeline-item-panel:not([hidden])').waitFor();
    step('M marks an event and opens its editor',
        (await page.locator('#timeline-item-panel').innerText()).toLowerCase().includes('event') && await eventually(
            () => page.evaluate(async () => (await import('/dev/js/video.js')).editor.events.length),
            (n) => n === 1) === 1);
    // Fill the event's label attributes.
    await page.locator('#timeline-item-panel .ma-attr[data-attr="size"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^L$/ }).click();
    await page.locator('#timeline-item-panel .ma-attr[data-attr="hand"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^right$/ }).click();
    // Item fields: leave the derived count wrong first to see validation block Save.
    await page.locator('.ma-field[data-field="pick_status"] .vf-sel__btn').click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: /^P$/ }).click();
    const packs = page.locator('.ma-field[data-field="packs_on_screen"] input');
    await fillStepper(packs, 7);
    const cases = page.locator('.ma-field[data-field="cases_placed"] input');
    await fillStepper(cases, 0);
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('field issue'));
    await page.click('#save-btn');
    await page.locator('.vf-note', { hasText: 'Fix the fields before saving' }).waitFor();
    step('a derived count mismatch blocks saving the video', true);
    await fillStepper(cases, 1);
    await eventually(() => page.locator('[data-validation-chip]').textContent(), (text) => text.includes('All required fields set'));
    await page.click('#save-btn');
    const savedVideo = await eventually(async () => {
        const videos = (await call(page, 'GET', '/projects/FieldsVideo/videos')).body;
        const video = videos[0];
        const response = (await call(page, 'GET', `/projects/FieldsVideo/items/${video.id}/response?set=0`)).body;
        return { video, response };
    }, (value) => value?.response?.events?.length === 1 && value.response.values?.cases_placed === 1);
    const event = savedVideo.response.events[0];
    step('Save stores the event with its label, attributes and the item fields',
        event?.label === 'case_placed' && event.values?.size === 'L' && event.values?.hand === 'right'
        && savedVideo.response.values.pick_status === 'P' && savedVideo.response.values.packs_on_screen === 7
        && savedVideo.response.values.cases_placed === 1 && savedVideo.response.values.device === 'TC52',
        JSON.stringify({ event: event?.values, values: savedVideo.response.values }));
    // Hold S to mark a segment from frame index 5 to 8.
    const timelineState = () => page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        return { index: editor.index, segments: editor.segments.length };
    });
    await page.locator('#video-canvas').click({ position: { x: 5, y: 5 } });
    for (let i = 0; i < 5; i++) await page.keyboard.press('ArrowRight');
    await page.keyboard.down('s');
    for (let i = 0; i < 3; i++) await page.keyboard.press('ArrowRight');
    await page.keyboard.up('s');
    await eventually(() => timelineState(), (value) => value?.segments === 1);
    const segPanel = (await page.locator('#timeline-item-panel').innerText()).toLowerCase();
    step('holding S marks a segment, with its editor open',
        segPanel.includes('segment') && segPanel.includes('hands occluded'), segPanel.slice(0, 80));
    await page.click('#save-btn');
    const savedSegment = await eventually(async () => {
        const videos = (await call(page, 'GET', '/projects/FieldsVideo/videos')).body;
        const response = (await call(page, 'GET', `/projects/FieldsVideo/items/${videos[0].id}/response?set=0`)).body;
        return response;
    }, (response) => response?.segments?.length === 1);
    step('the segment is saved with its frame span',
        savedSegment.segments[0]?.frame < savedSegment.segments[0]?.end_frame
        && savedSegment.segments[0]?.seconds < savedSegment.segments[0]?.end_seconds,
        JSON.stringify(savedSegment.segments[0]));
    // [ and ] jump between events and segments.
    const beforeJump = await timelineState();
    await page.keyboard.press('[');
    const atPrev = await eventually(() => timelineState(), (value) => value.index !== beforeJump.index);
    await page.keyboard.press('[');
    const atEvent = await eventually(() => timelineState(), (value) => value.index === 0);
    await page.keyboard.press(']');
    const atNext = await eventually(() => timelineState(), (value) => value.index !== 0);
    step('[ and ] jump between events and segments',
        atPrev.index !== beforeJump.index && atEvent.index === 0 && atNext.index > 0,
        `${beforeJump.index} -> ${atPrev.index} -> ${atEvent.index} -> ${atNext.index}`);
    await snap('fields-video-timeline');
    await axe('the video timeline editor', '.vv-shell');
    // Delete the selected segment through the item editor.
    await page.locator('#timeline-item-panel button', { hasText: 'Delete' }).click();
    const confirm = page.locator('dialog.vf-dialog[open]');
    await confirm.waitFor();
    await confirm.locator('button[type="submit"]').click();
    await eventually(() => timelineState(), (value) => value?.segments === 0);
    step('a timeline item can be deleted with the confirmation dialog', true);
});
