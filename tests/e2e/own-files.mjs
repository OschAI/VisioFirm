/**
 * A project's files: the export says what it holds before and after, and its ZIP
 * put into a new project brings the classes, attributes and images back.
 *
 * Expects `tests/e2e/serve.py` running, with `pwuser`.
 */
import { readFile } from 'node:fs/promises';
import { shoot } from './edges-lib.mjs';
import { axe, BASE, call, finish, login, RUN, session, step } from './keyboard-lib.mjs';
import { openShapes } from './shapes-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

const page = await login('pwuser');
const CLASSES = ['van', 'unused', 'car, small'];
const COLOR = [{ key: 'color', type: 'select', options: ['red', 'blue'] }];
const DRAWN = [
    { label: 'car, small', kind: 'Rect', bbox: [100, 100, 200, 150], attributes: { color: 'red' } },
    { label: 'van', kind: 'Rect', bbox: [400, 200, 100, 80] },
];

/** Three pictures: one annotated, one approved with nothing on it, one that nobody looked at. */
async function project(name) {
    const made = await openShapes(page, name, 'Bounding Box', DRAWN, CLASSES, 3, { attributes: { 'car, small': COLOR } });
    await call(page, 'POST', `/projects/${made}/images/bulk`, { action: 'status', images: ['shot_2.png'], stage: 'done' });
    await eventually(() => contentsOf(made), ({ empty }) => empty === 1);
    return made;
}
const contentsOf = (name) => call(page, 'POST', `/projects/${name}/exports/contents`, {});

/** The export dialog, from the project's images. */
async function openExport() {
    await page.click('#viewport-btn-annotation');
    await page.click('#export-btn');
}

const says = (find, wanted) => eventually(() => page.locator(find).innerText(), (text) => wanted.test(text)).then((text) => [wanted.test(text), text]);
const downloaded = async (press) => {
    const [file] = await Promise.all([page.waitForEvent('download'), press()]);
    return { name: file.suggestedFilename(), mimeType: 'application/zip', buffer: await readFile(await file.path()) };
};

await session('what an export holds', async () => {
    await project('Holds');
    await openExport();
    step('before: how many, and why', ...await says('#export-scope', /^Exports 2 of 3 images: 1 annotated, 1 approved as empty\./));
    await axe(page, 'the export dialog with its switch', '#export-modal');
    await shoot(page, 'export-holds');
    const others = page.getByLabel('Also 1 image not annotated yet, without annotations');
    await others.check();
    step('with the others', ...await says('#export-scope', /^Exports 3 of 3 images: 1 annotated, 1 approved as empty, 1 not annotated\./));
    await others.uncheck();
    await says('#export-scope', /^Exports 2 of 3/);
    await page.locator('.format-card[data-format="COCO"]').click();
    await page.click('#next-export-button');
    step('it is not split unless asked to', !(await page.locator('#enable-splitting').isChecked()));
    await downloaded(() => page.click('#confirm-export'));
    step('after: how many', ...await says('.vf-tray', /Exported COCO · 2 images[^]*1 image not annotated, left out/));
    await shoot(page, 'export-held');
});

await session('an own ZIP put into a new project', async () => {
    const made = await project('Origin');
    await openExport();
    await page.locator('.format-card[data-format="COCO"]').click();
    await page.click('#next-export-button');
    const file = await downloaded(() => page.click('#confirm-export'));
    await visit(page, `${BASE}/projects/new`);
    await page.fill('#project-name', `Back ${RUN}`);
    await page.locator('#create-zone input[data-files]').setInputFiles([file]);
    const take = page.locator('#take-classes');
    await take.waitFor();
    step('the files in the ZIP are seen', ...await says('#annotation-summary', /1 annotated image found in .*\.zip\/annotations\/instances_train\.json/));
    step('and their classes and attributes', ...await says('.files-offer', /3 classes: van, unused, "car, small"\.[^]*car, small: color \(red\)/));
    await axe(page, 'what the files hold', '#annotation-summary');
    await shoot(page, 'zip-offer');
    await take.click();
    step('one click takes them', ...await says('.files-offer', /The project gets these classes and attributes\./));
    step('into the field, in their order', await page.inputValue('#class-names') === 'van, unused, "car, small"', await page.inputValue('#class-names'));
    await shoot(page, 'zip-taken');
    await eventually(() => page.locator('#create-btn').isEnabled());
    await Promise.all([page.waitForURL(/\/annotation\//), page.click('#create-btn')]);
    await settled(page);
    const back = decodeURIComponent(new URL(page.url()).pathname.split('/').pop());
    step('the same images are there, the empty one as such', JSON.stringify(await contentsOf(back)) === JSON.stringify({ ...await contentsOf(made), left_out: 0 }), JSON.stringify(await contentsOf(back)));
    const objects = async (name) => {
        const { annotations } = await call(page, 'GET', `/projects/${name}/images/shot_1.png/annotations`);
        return JSON.stringify(annotations.map(({ label, bbox, attributes }) => [label, bbox, attributes]));
    };
    step('with the same objects', await objects(back) === await objects(made), await objects(back));
});

await finish();
