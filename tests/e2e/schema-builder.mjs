/**
 * The Tasks & fields page (project.json builder/JSON, impact preview, columns,
 * versions, templates), and the template gallery and Custom entry on the
 * new-project page.
 */
import { BASE, PROJECT, RUN, axe, call, drivingScenes, openDialog, page, pickOption, run, snap, step } from './fields-lib.mjs';
import { png } from './png.mjs';
import { eventually, settled, visit } from './waits.mjs';

await run(async () => {
    await drivingScenes();

    // ---------------------------------------------- template gallery & Custom
    await visit(page, `${BASE}/projects/new`);
    const templates = await eventually(() => page.locator('#template-rows .np-template').count(), (n) => n >= 5);
    const names = await page.locator('#template-rows .np-template .np-template-name > span').allTextContents();
    step('the new-project gallery lists the five templates',
        templates >= 5 && ['Driving scenes', 'Retail shelf audit', 'Medical study', 'Street multimodal', 'Count events in a video']
            .every((name) => names.some((text) => text.includes(name))), names.join(' | ').slice(0, 160));
    await page.locator('#template-rows .np-template', { hasText: 'Count events in a video' }).click();
    step('choosing a template shows its tasks and fields, and hides classes and tasks inputs',
        (await page.locator('#task-hero [data-title]').textContent()) === 'Count events in a video'
        && await page.locator('#classes-option').isHidden()
        && await page.locator('#tasks-option').isHidden()
        && await page.locator('#fps-option').isVisible(),
        await page.locator('#task-hero [data-title]').textContent());
    await snap('fields-new-project-templates');
    await axe('the template gallery', '#templates-section');
    await page.locator('#template-custom').click();
    step('the Custom entry brings back the project type picker',
        (await page.locator('#task-hero [data-title]').textContent()) === 'Object detection'
        && await page.locator('#classes-option').isVisible());
    // Keyboard-only: focus a template row and pick it with Enter.
    await page.locator('#template-rows .np-template', { hasText: 'Driving scenes' }).focus();
    await page.keyboard.press('Enter');
    step('a template can be chosen from the keyboard',
        (await page.locator('#task-hero [data-title]').textContent()) === 'Driving scenes');

    // Import project.json as a new template.
    const importDoc = {
        media: 'image',
        tasks: [{ key: 'things', name: 'Things', type: 'box', classes: ['thing'] }],
        fields: [{ key: 'note', type: 'text' }],
        columns: [],
    };
    await page.setInputFiles('#template-import-file', {
        name: 'custom-schema.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(importDoc)),
    });
    const promptDialog = await openDialog(page, 'import template prompt');
    await promptDialog.locator('input.vf-input').fill(`Imported ${RUN}`);
    await promptDialog.locator('button[type="submit"]').click();
    await eventually(() => page.locator('#template-rows .np-template').allTextContents(),
        (texts) => texts.some((text) => text.includes(`Imported ${RUN}`)));
    step('project.json import adds a saved template and selects it',
        (await page.locator('#task-hero [data-title]').textContent()) === `Imported ${RUN}`);

    // Create a project from the Driving scenes template through the form.
    const tplName = `TplMade${RUN}`;
    await page.locator('#template-rows .np-template', { hasText: 'Driving scenes' }).click();
    await page.fill('#project-name', tplName);
    await page.setInputFiles('#create-zone input[data-files]', [
        { name: 'a.png', mimeType: 'image/png', buffer: png(1) },
        { name: 'b.png', mimeType: 'image/png', buffer: png(2) },
    ]);
    await eventually(() => page.locator('#create-btn').isEnabled(), (on) => on);
    await Promise.all([page.waitForURL(/\/annotation\//), page.click('#create-btn')]);
    const made = await call(page, 'GET', `/projects/${tplName}/schema`);
    step('creating from a template applies its tasks, fields and columns',
        made.status === 200 && made.body.tasks.length === 1 && made.body.fields.length === 3 && made.body.columns.length === 3,
        `${made.body?.tasks?.length} tasks, ${made.body?.fields?.length} fields, ${made.body?.columns?.length} columns`);

    // ------------------------------------------- settings: Tasks & fields
    await visit(page, `${BASE}/projects/${PROJECT}/settings#tasks`);
    await page.locator('#fields-outline .vf-outline-row[data-field="time_of_day"]').waitFor();
    await settled(page);
    const outlineText = await page.locator('#fields-outline').innerText();
    step('the fields outline lists item fields and class attributes',
        outlineText.includes('Time of day') && outlineText.includes('Occluded') && outlineText.includes('Vehicles'));
    await snap('fields-settings-builder');
    await axe('the Tasks & fields page', '#tasks');

    const openMore = (dialog) => dialog.locator('summary', { hasText: 'More settings' }).click();
    // Add a text field.
    await page.click('#field-add');
    let dialog = await openDialog(page, 'add field');
    await dialog.locator('input[aria-label="Name"]').fill('review_note');
    await pickOption(dialog, 'Type', 'Text');
    await openMore(dialog);
    await dialog.locator('input[aria-label="Group"]').fill('Quality');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#fields-outline .vf-outline-row[data-field="review_note"]').waitFor();
    await settled(page);
    let schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.fields?.some((f) => f.key === 'review_note'));
    step('the dialog\'s Save stores the field and bumps the schema version',
        schema.fields.some((f) => f.key === 'review_note' && f.group === 'Quality') && schema.version >= 2,
        `version ${schema.version}`);
    await settled(page);
    await eventually(() => page.locator('#schema-status').textContent(), (text) => text.includes('Saved'));

    // Add a conditional field and a Tags field (shown in the editor bottom bar).
    await page.click('#field-add');
    dialog = await openDialog(page, 'add conditional field');
    await dialog.locator('input[aria-label="Name"]').fill('night_note');
    await pickOption(dialog, 'Type', 'Text');
    await openMore(dialog);
    await pickOption(dialog, 'Show when field', 'Time of day');
    await dialog.locator('input[aria-label="Show when value"]').fill('night');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#fields-outline .vf-outline-row[data-field="night_note"]').waitFor();
    await settled(page);
    await page.click('#field-add');
    dialog = await openDialog(page, 'add tags field');
    await dialog.locator('input[aria-label="Name"]').fill('scene_tags');
    await pickOption(dialog, 'Type', 'Choice');
    await dialog.locator('input[aria-label="Values"]').fill('indoor, outdoor');
    await openMore(dialog);
    await dialog.locator('input[aria-label="Group"]').fill('Tags');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#fields-outline .vf-outline-row[data-field="scene_tags"]').waitFor();
    schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.fields?.some((f) => f.key === 'scene_tags') && doc.fields.some((f) => f.key === 'night_note'));
    const nightDef = schema.fields.find((f) => f.key === 'night_note');
    step('show_if and a Tags choice field are saved',
        nightDef?.show_if?.field === 'time_of_day' && nightDef.show_if.equals === 'night'
        && schema.fields.find((f) => f.key === 'scene_tags')?.group === 'Tags',
        JSON.stringify(nightDef?.show_if));

    // Columns: add a metadata column and a field-backed editor column.
    await eventually(() => page.locator('#columns-count').textContent(), (text) => text.startsWith('3 of 10'));
    await page.click('#column-add');
    dialog = await openDialog(page, 'add metadata column');
    await dialog.locator('input[aria-label="Column name"]').fill('Camera');
    await pickOption(dialog, 'Column source', 'Metadata');
    await dialog.locator('input[aria-label="Metadata key"]').fill('camera');
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#columns-table-body tr[data-column="camera"]').waitFor();
    await page.click('#column-add');
    dialog = await openDialog(page, 'add field column');
    await dialog.locator('input[aria-label="Column name"]').fill('Weather');
    await pickOption(dialog, 'Column source', 'Field');
    await pickOption(dialog, 'Item field', 'Weather (weather)');
    await dialog.locator('input[aria-label="Show in the editor"]').check();
    await dialog.locator('button[type="submit"]').click();
    await page.locator('#columns-table-body tr[data-column="weather"]').waitFor();
    // Show the existing Vehicles count column in the editor too.
    await page.locator('#columns-table-body button[aria-label="Edit column Vehicles"]').click();
    dialog = await openDialog(page, 'edit vehicles column');
    await dialog.locator('input[aria-label="Show in the editor"]').check();
    await dialog.locator('button[type="submit"]').click();
    step('the Columns table shows the counter and the new rows',
        (await page.locator('#columns-count').textContent()).startsWith('5 of 10')
        && (await page.locator('#columns-table-body').innerText()).includes('Camera'));
    await snap('fields-settings-columns');
    await page.click('#schema-save');
    schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.columns?.length === 5);
    const weatherCol = schema.columns.find((c) => c.key === 'weather');
    step('columns save with their source, format and editor flag',
        weatherCol?.source?.type === 'field' && weatherCol.source.field === 'weather' && weatherCol.show_in_editor === true
        && schema.columns.find((c) => c.key === 'camera')?.source?.type === 'meta'
        && schema.columns.find((c) => c.key === 'vehicles')?.show_in_editor === true,
        JSON.stringify(weatherCol?.source));

    // JSON tab.
    await page.click('#schema-tab-json');
    const jsonText = await page.locator('#schema-json').inputValue();
    step('the JSON tab shows the typed project.json', jsonText.includes('"review_note"') && jsonText.includes('"columns"'));
    await page.click('#schema-tab-builder');
    await page.locator('#schema-builder').waitFor({ state: 'visible' });

    // Export project.json.
    const [download] = await Promise.all([page.waitForEvent('download'), page.click('#schema-export')]);
    step('Export project.json downloads the document', download.suggestedFilename() === 'project.json');

    // Save as template.
    await page.click('#schema-template');
    dialog = await openDialog(page, 'save as template');
    await dialog.locator('input[aria-label="Template name"]').fill(`Fields template ${RUN}`);
    await dialog.locator('textarea[aria-label="Description"]').fill('From the fields test');
    await dialog.locator('button[type="submit"]').click();
    const savedTemplates = await eventually(async () => (await call(page, 'GET', '/templates')).body,
        (list) => Array.isArray(list) && list.some((t) => t.name === `Fields template ${RUN}`));
    step('Save as template adds it to the gallery', savedTemplates.some((t) => t.name === `Fields template ${RUN}` && !t.builtin));

    // Impact preview: removing a field is destructive.
    await page.locator('#fields-outline .vf-outline-row[data-field="review_note"] button[aria-label="Remove review_note"]').click();
    await page.click('#schema-save');
    const impact = await openDialog(page, 'impact preview');
    await impact.waitFor();
    const impactText = await impact.innerText();
    step('removing a field opens the impact preview with archive or map',
        impactText.includes('field removed') && impactText.includes('Archive') && impactText.includes('Map')
        && impactText.includes('affected'),
        impactText.slice(0, 100));
    await snap('fields-impact-preview', impact);
    await impact.locator('.vf-strategy[data-strategy="archive"]').click();
    await impact.locator('button.vf-btn--primary').click();
    schema = await eventually(async () => (await call(page, 'GET', `/projects/${PROJECT}/schema`)).body,
        (doc) => doc?.fields && !doc.fields.some((f) => f.key === 'review_note'));
    step('confirming the impact applies the change and records a version',
        !schema.fields.some((f) => f.key === 'review_note') && schema.version >= 5, `version ${schema.version}`);

    // Versions history.
    await page.locator('#schema-history summary').click();
    const versionRows = await eventually(() => page.locator('#schema-history-list li').count(), (n) => n >= 3);
    step('the schema versions history lists the snapshots', versionRows >= 3, String(versionRows));
    const older = page.locator('#schema-history-list li[data-version="1"] button');
    if (await older.count()) {
        await older.click();
        await page.locator('#schema-version-banner:not([hidden])').waitFor();
        await settled(page);
        step('an older version can be viewed read-only in the JSON tab',
            (await page.locator('#schema-version-banner').innerText()).includes('Viewing version 1')
            && await page.locator('#schema-json').evaluate((el) => el.readOnly));
        await page.locator('#schema-version-banner button').click();
        await page.locator('#schema-version-banner').waitFor({ state: 'hidden' });
        await page.click('#schema-tab-builder');
        await page.locator('#schema-builder').waitFor({ state: 'visible' });
    } else {
        step('an older version can be viewed read-only in the JSON tab', false, 'no version 1 row');
    }
});
