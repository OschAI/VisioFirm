/** What the chapters do in the image editor and its browser. */
import { drawBox, imagePoint } from './cinema.mjs';
import { until } from './stage.mjs';

const CLASSES = '#class-tags-container';

/** The images of a project, and one of them opened. */
export async function openImages(s, project, picture) {
    await s.open(`/annotation/${project}`, '#image-grid .vb-cell:not(.is-loading)');
    await foldPanel(s);
    if (picture) await openPicture(s, picture);
}

/** Off camera: the picture gets the place of the panel beside it, unless it has it: the page remembers that. */
export async function foldPanel(s) {
    const folded = await s.page.locator('#side-panel').evaluate((panel) => panel.classList.contains('is-folded'));
    if (!folded) await s.page.locator('#side-panel-fold').dispatchEvent('click');
}

/** Click one of the filters above the pictures, and wait for the `count` pictures that match. */
export async function filter(s, name, count) {
    await s.click(s.button(name, s.page.getByRole('group', { name: 'Show' })), { settle: 0 });
    await until(`${count} pictures match`, async () => await s.page.locator('#image-grid .vb-cell:not(.is-loading):visible').count() === count);
    await s.hold(700);
}

export async function openPicture(s, name) {
    await s.click(s.page.locator(`#image-grid .vb-cell[data-tip="${name}"]:visible`).first(), { settle: 100 });
    await shown(s, name);
}

/** Back to all the pictures; the pointer goes off the button that is there now. */
export async function backToGrid(s) {
    await s.click(s.button('Grid'), { settle: 300 });
    await s.sees('#image-grid .vb-cell:not(.is-loading)');
    await s.move({ x: 900, y: 420 });
}

/** `name` is on the canvas, drawn and at rest. */
export async function shown(s, name) {
    await s.page.waitForFunction(async (wanted) => {
        const { editor } = await import('/dev/js/editor.js');
        const veil = document.getElementById('loading-overlay');
        return decodeURIComponent(editor.url ?? '').endsWith(wanted) && document.getElementById('labeling-canvas').offsetWidth > 0
            && (!veil || veil.hidden || getComputedStyle(veil).display === 'none');
    }, name);
    await s.hold(500);
}

/** What is annotated on the picture in the page: annotations, or suggestions. */
export const annotations = (s, suggested = false) => s.page.evaluate(async (wanted) => {
    const { editor } = await import('/dev/js/editor.js');
    return editor.annotations.filter((one) => Boolean(one.isPreannotation) === wanted).map(({ type, label }) => ({ type, label }));
}, suggested);

/** The button of a class, under the picture. */
export const classButton = (s, name) => s.button(name, CLASSES);

/** Drag a box around a thing, and wait until it is there. */
export async function box(s, thing) {
    const before = (await annotations(s)).length;
    s.cursor = await imagePoint(s.page, thing.x + thing.width, thing.y + thing.height);
    await drawBox(s.page, thing, { inset: 0.01 });
    await until('the box is drawn', async () => (await annotations(s)).length > before);
}

/** Click at a place of the picture. */
export async function pressOn(s, x, y) { await s.press(await imagePoint(s.page, x, y)); }

export const pressMiddle = (s, thing) => pressOn(s, thing.x + thing.width / 2, thing.y + thing.height / 2);

/** The chip beside Approve, once it says that the server has the work. */
export const saved = (s) => s.sees(s.button(/^(Draft saved|Saved)/));

/** Choose a model for the whole project in the dialog that Pre-annotate opens, and run it. */
export async function preannotate(s, model, words) {
    await s.click(s.button('Pre-annotate'), { settle: 600 });
    const dialog = s.dialog();
    await s.click(dialog.getByRole('radio', { name: /Pretrained/ }));
    await s.pick(dialog.getByRole('combobox', { name: 'Pretrained model' }), model);
    await s.say(words);
    await s.click(s.button('Run pre-annotation'));
}

/** Off camera: a model's suggestions on these pictures, whatever is annotated there. */
export async function suggest(s, project, images) {
    const job = await s.api('iris', 'POST', `/projects/${project}/predictions`, { mode: 'custom-model', model: 'rtdetr-v2-r18', device: 'cuda', images });
    const { state } = await until('the model is done', async () => {
        const now = await s.api('iris', 'GET', `/jobs/${job.id}?wait=20`);
        return ['completed', 'failed', 'cancelled'].includes(now.state) && now;
    }, 300_000);
    if (state !== 'completed') throw new Error(`The model's run ${state}`);
}
