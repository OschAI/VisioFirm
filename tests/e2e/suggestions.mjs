/**
 * What a model suggested, decided one at a time: by the buttons over the
 * picture and by the keys, taken back in one step, and left alone by a save.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does, with the modules
 * under /dev/js/ that shapes-lib.mjs looks into.
 */
import { call, chipSays, finish, login, openEditor, press, session, step } from './keyboard-lib.mjs';
import { onPage, openShapes } from './shapes-lib.mjs';
import { eventually, settled } from './waits.mjs';

const page = await login('pwuser');
const IMAGE = 'shot_1.png';

/** The first picture of a new project with these suggestions, open. */
async function suggested(title, setup, predictions) {
    const name = await openShapes(page, title, setup, []);
    const answer = await call(page, 'PUT', `/projects/${name}/images/${IMAGE}/predictions`, { origin: 'model:x', replace: false, predictions });
    if (answer?.detail) throw new Error(JSON.stringify(answer));
    await openEditor(page, name);
    return name;
}

/** The objects in view: "car", or "car?" for a suggestion; the one selected in brackets. */
const objects = () => page.evaluate(async () => {
    const { editor: g } = await import('/dev/js/editor.js');
    return g.annotations.map((a) => (a === g.selected ? `[${a.label}${a.isPreannotation ? '?' : ''}]` : `${a.label}${a.isPreannotation ? '?' : ''}`)).join(' ');
});
/** What the server has of the picture. */
async function stored(name) {
    const { annotations, predictions, reviewed } = await call(page, 'GET', `/projects/${name}/images/${IMAGE}/annotations`);
    const labels = (found) => found.map(({ label }) => label).join();
    return `${labels(annotations)} | ${labels(predictions)} | ${reviewed ? 'approved' : 'open'}`;
}
const is = async (what, wanted, read = objects) => {
    const found = await eventually(read, (now) => now === wanted);
    step(what, found === wanted, String(found ?? await read()));
};
const accept = page.locator('#accept-suggestion');
const reject = page.locator('#reject-suggestion');

const BOXES = [
    { label: 'car', bbox: [100, 100, 100, 80], confidence: 0.9 },
    { label: 'van', bbox: [400, 100, 100, 80], confidence: 0.8 },
    { label: 'bus', bbox: [100, 400, 100, 80], confidence: 0.7 },
];

await session('one suggestion, by the buttons', async () => {
    const name = await suggested('ByMouse', 'Bounding Box', BOXES);
    step('with none selected there is nothing to decide', await accept.isDisabled() && await reject.isDisabled());
    await page.click('#select-mode');
    await page.mouse.click(...await onPage(page, 450, 140));
    await is('a click selects one', 'car? [van?] bus?');
    await accept.click();
    await is('Accept takes that one, and leaves the others', 'car? [van] bus?');
    await settled(page);
    step('decided, it is not asked about again', await accept.isDisabled());
    await press(page, 'Control+z');
    await is('one undo takes it back', 'car? [van?] bus?');
    await press(page, 'Control+y');
    await page.mouse.click(...await onPage(page, 150, 440));
    await reject.click();
    await is('Reject drops the selected one', 'car? van');
    await press(page, 'Control+z');
    await is('and one undo brings it back', 'car? van bus?');
    await press(page, 'Control+y', 'Control+s');
    await chipSays(page);
    await is('a save stores what was decided, and what was not', 'van | car | open', () => stored(name));
});

await session('one suggestion, by the keys', async () => {
    const name = await suggested('ByKeys', 'Bounding Box', BOXES);
    await press(page, 'u');
    await is('U selects the first', '[car?] van? bus?');
    await press(page, 'y');
    await is('Y accepts it', '[car] van? bus?');
    await press(page, 'u', 'n');
    await is('U goes on to the next, and N rejects it', 'car bus?');
    await press(page, 'u');
    await is('U goes on from where it was', 'car [bus?]');
    await press(page, 'Control+z');
    await is('the last decision is undone first', 'car van? [bus?]');
    await press(page, 'Control+s');
    await chipSays(page);
    await is('and what is left is saved as suggestions', 'car | van,bus | open', () => stored(name));

    await call(page, 'PATCH', '/me/shortcuts', { shortcuts: { 'suggestion.accept': ['j'] } });
    await openEditor(page, name);
    await press(page, 'u', 'y');
    await is('with another key chosen for it, Y does nothing', 'car [van?] bus?');
    await press(page, 'j');
    await is('and that key accepts', 'car [van] bus?');
    await call(page, 'PUT', '/me/shortcuts', { shortcuts: {} });
    await press(page, 'Control+s');
    await chipSays(page);
});

await session('a suggestion that does not show', async () => {
    await suggested('ByHidden', 'Bounding Box', BOXES);
    await page.locator('#prediction-filter > button').first().click();
    await page.keyboard.press('Escape');
    await press(page, 'u', 'u');
    await is('the second is selected', 'car? [van?] bus?');
    await page.evaluate(() => {
        const least = document.getElementById('pf-confidence');
        least.value = '0.85';
        least.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await press(page, 'y');
    await is('Y accepts nothing that is hidden', 'car? [van?] bus?');
    await press(page, 'n');
    await is('nor does N reject it', 'car? [van?] bus?');
    step('and the buttons say so', await accept.isDisabled() && await reject.isDisabled());
});

await session('another picture begins with its first suggestion', async () => {
    const name = await suggested('ByPicture', 'Bounding Box', BOXES);
    const other = await call(page, 'GET', `/projects/${name}/images/page?limit=5`);
    step('there is another picture', other.items.length > 1, String(other.items.length));
    const second = other.items.map(({ filename }) => filename).find((filename) => filename !== IMAGE);
    await call(page, 'PUT', `/projects/${name}/images/${second}/predictions`, { origin: 'model:x', replace: false, predictions: BOXES });
    await press(page, 'u', 'u', 'u', 'n');
    await is('the last one is rejected', 'car? van?');
    await press(page, 'ArrowRight');
    await is('the next picture has its own', 'car? van? bus?');
    await press(page, 'u');
    await is('and U begins with the first of them', '[car?] van? bus?');
});

await session('one suggested text', async () => {
    const name = await suggested('ByText', 'Text Recognition (OCR)', [{ label: 'text', bbox: [100, 100, 100, 30], text: 'STOP', confidence: 0.62 }]);
    await press(page, 'u', 'y', 'Control+s');
    await chipSays(page);
    const { annotations: [text] } = await call(page, 'GET', `/projects/${name}/images/${IMAGE}/annotations`);
    step('accepted, how sure the engine was stays known', text?.text === 'STOP' && text.text_meta?.confidence === 0.62, JSON.stringify(text));
});

await session('one suggested class of an image', async () => {
    const name = await suggested('ByImage', 'Classification', [{ label: 'van', confidence: 0.8 }]);
    await accept.click();
    await is('the class suggested for the image is accepted', 'van');
    await press(page, 'Control+z');
    await reject.click();
    await is('or rejected', '');
    step('and the class bar shows none', await page.locator('.class-tag.selected').count() === 0);
    await press(page, 'Control+z', 'y', 'Control+s');
    await chipSays(page);
    await is('the class accepted is saved', 'van |  | open', () => stored(name));
});

await session('one suggested mask of a label map', async () => {
    const mask = (x, y, across, down) => ({ size: [640, 960], counts: [x * 640 + y,
        ...Array.from({ length: across - 1 }, () => [down, 640 - down]).flat(), down, (960 - x - across) * 640 + 640 - y - down] });
    const name = await suggested('ByMask', 'Semantic Segmentation', [
        { label: 'car', mask: mask(100, 100, 100, 80), bbox: [100, 100, 100, 80], confidence: 0.9 },
        { label: 'van', mask: mask(700, 400, 100, 80), bbox: [700, 400, 100, 80], confidence: 0.8 }]);
    await page.locator('.class-tag-label', { hasText: 'van' }).click();
    await accept.click();
    await is('the mask of the class in hand is accepted', 'car? van');
    await press(page, 'u', 'n');
    await is('U takes the class of the next, and N rejects it', 'van');
    await press(page, 'Control+s');
    await chipSays(page);
    await is('and that is what is saved', 'van |  | open', () => stored(name));
});

await session('Save keeps the suggestions, Approve takes them', async () => {
    const name = await suggested('SaveApprove', 'Bounding Box', BOXES);
    await page.click('#save-btn');
    await chipSays(page);
    await is('Save stores the work, and accepts nothing', ' | car,van,bus | open', () => stored(name));
    await press(page, 'Control+Shift+S');
    await chipSays(page, /^Saved/);
    await is('Approve says the image is done', 'car,van,bus |  | approved', () => stored(name));
});

await finish();
