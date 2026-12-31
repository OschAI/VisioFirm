/**
 * A photo that a phone stored on its side (EXIF orientation): what is drawn on
 * it as the browser shows it is where the exported labels say.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does, with the modules
 * under /dev/js/ that shapes-lib.mjs looks into, and such photos under
 * /dev/turned/, with a red block at a known place.
 */
import { BASE, call, chipSays, finish, login, openEditor, press, RUN, session, step } from './keyboard-lib.mjs';
import { onPage } from './shapes-lib.mjs';
import { unzip } from './unzip.mjs';
import { settled } from './waits.mjs';

const page = await login('pwuser');
/** As in tests/turned_pictures.py. */
const UPRIGHT = [80, 128, 16, 80, 32, 24];
/** Chrome and Firefox show a WebP as it is stored: on its side. Once they turn it, core/pictures.py has to. */
const SHOWN = { jpg: UPRIGHT, png: UPRIGHT, webp: [128, 80, 80, 32, 24, 32] };
const near = (a, b, by) => Math.abs(a - b) <= by;

for (const [kind, [WIDTH, HEIGHT, X, Y, ACROSS, DOWN]] of Object.entries(SHOWN)) {
    await session(`a box drawn on a turned ${kind}`, async () => {
        const { name } = await call(page, 'POST', '/projects', { name: `Sideways${kind}${RUN}`, setup_type: 'Bounding Box', classes: ['car'] });
        await page.evaluate(async ([project, file]) => {
            const form = new FormData();
            form.append('files', await (await fetch(`/dev/turned/6/${file}`)).blob(), file);
            await fetch(`/api/v1/projects/${project}/images`, { method: 'POST', body: form });
        }, [name, `photo.${kind}`]);
        await openEditor(page, name);
        const shown = (await page.locator('.image-info-text').innerText()).trim();
        step('the editor shows it as every browser does', shown.endsWith(`${WIDTH}×${HEIGHT}`), shown);
        const { items: [listed] } = await call(page, 'GET', `/projects/${name}/images/page?limit=1`);
        step('and the server has that size', listed.width === WIDTH && listed.height === HEIGHT, `${listed.width}x${listed.height}`);

        await page.click('#rect-mode');
        await page.mouse.move(...await onPage(page, X, Y));
        await page.mouse.down();
        await page.mouse.move(...await onPage(page, X + ACROSS, Y + DOWN), { steps: 6 });
        await page.mouse.up();
        await settled(page);
        await press(page, 'Control+s');
        await chipSays(page);

        const answer = await page.request.post(`${BASE}/api/v1/projects/${name}/exports`, { data: { format: 'YOLO' } });
        const row = unzip(await answer.body(), 'train/labels/photo.txt') ?? '';
        const [, cx, cy, w, h] = row.trim().split(' ').map(Number);
        const wanted = [(X + ACROSS / 2) / WIDTH, (Y + DOWN / 2) / HEIGHT, ACROSS / WIDTH, DOWN / HEIGHT];
        step('the YOLO label lies on the block', [cx, cy, w, h].every((value, i) => near(value, wanted[i], 0.02)), `${row} for ${wanted}`);
    });
}

await finish();
