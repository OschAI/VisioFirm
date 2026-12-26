/** What the suites of the image editor's shapes share: a project with shapes on its first picture, and where they are on the page. */
import { call, openEditor, RUN } from './keyboard-lib.mjs';
import { eventually } from './waits.mjs';

/** A project of a preset, or with one task of a type (or of each of several), with white 960x640 pictures, shot_1.png and on, the first annotated with `annotations`, open in the editor; `more` goes with the request for it. */
export async function openShapes(page, name, setup, annotations, classes = ['car', 'van'], pictures = 2, more = {}) {
    const made = await call(page, 'POST', '/projects', { name: `${name}${RUN}`, upload_id: null, ...more, ...(/[A-Z]/.test(setup)
        ? { setup_type: setup, classes } : { setup_type: 'Multi-task', tasks: setup.split(' ').map((type) => ({ key: type, name: type, type, classes })) }) });
    if (made.detail) throw new Error(JSON.stringify(made));
    await page.evaluate(async ([folder, count]) => {
        const form = new FormData();
        for (let i = 1; i <= count; i++) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 960, height: 640 });
            canvas.getContext('2d').fillRect(0, 0, 960, 640);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), `shot_${i}.png`);
        }
        await fetch(`/api/v1/projects/${folder}/images`, { method: 'POST', body: form });
    }, [made.name, pictures]);
    await eventually(() => call(page, 'GET', `/projects/${made.name}/images/page?limit=${pictures}`), (found) => found.items?.length === pictures);
    await call(page, 'PUT', `/projects/${made.name}/images/shot_1.png/annotations`, { draft: true, annotations });
    await openEditor(page, made.name);
    return made.name;
}

/** A point of the image, on the page. */
export const onPage = (page, x, y) => page.evaluate(async ([ix, iy]) => {
    const { canvas, viewport } = (await import('/dev/js/editor.js')).editor;
    const { left, top } = canvas.getBoundingClientRect();
    return [left + viewport.x + ix * viewport.zoom, top + viewport.y + iy * viewport.zoom];
}, [x, y]);

/** The next frames, those that show what was just done. */
export const frames = (page, count) => page.evaluate(async (left) => {
    for (let i = 0; i < left; i++) await new Promise((next) => { requestAnimationFrame(next); });
}, count);

/**
 * How the canvas differs from one drawn anew, with nothing kept from before:
 * how many pixels, and by how much at most, of 255. What moves by itself has
 * to stand still: ask for less motion. `look` tells what the canvas shows.
 * `of` is the module of the editor, and `which` the name of its canvas there.
 */
export const againstDrawnAnew = (page, of = 'editor', which = 'canvas') => page.evaluate(async ([module, name]) => {
    const { editor } = await import(`/dev/js/${module}.js`);
    const canvas = editor[name];
    const drawn = async () => {
        for (let i = 0; i < 3; i++) await new Promise((next) => { requestAnimationFrame(next); });
        return canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    };
    const is = await drawn();
    editor.annotationsChanged();
    const should = await drawn();
    let [pixels, most, look] = [0, 0, 0];
    for (let i = 0; i < is.length; i++) {
        look = (look * 31 + is[i]) | 0;
        if (is[i] === should[i]) continue;
        pixels++;
        most = Math.max(most, Math.abs(is[i] - should[i]));
    }
    return { pixels, most, look };
}, [of, which]);
