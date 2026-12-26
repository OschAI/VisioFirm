/**
 * The keyboard where it can do harm or nothing: other layouts, keys of a
 * video's several tasks, what undo leaves selected, attribute mode beside what
 * is being drawn, and text, keypoints and tasks.
 *
 * Expects `tests/e2e/serve.py` running, as keyboard.mjs does.
 */
import { BOXES, choose, clickAt, drag, expected, fresh, leavingEdits, owner, project, same, task, video, videoProject, write } from './edges-lib.mjs';
import { BASE, call, chipSays, clearFocus, editor, finish, layoutKey, openEditor, openVideo, press, problems, refused, step } from './keyboard-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

await fresh('other layouts', async () => {
    const name = await project('Layouts', { setup_type: 'Segmentation', classes: ['car', 'van'] });
    const page = owner;
    await openEditor(page, name);
    const combos = await page.evaluate(async () => {
        const { comboOf } = await import('/dev/js/core/keys.js');
        const of = (key, code, held = {}) => comboOf(new KeyboardEvent('keydown', { key, code, ...held }));
        return [
            ['AZERTY ?', of('?', 'KeyM', { shiftKey: true }), '?'],
            ['AZERTY ,', of(',', 'KeyM'), ','],
            ['AZERTY a', of('a', 'KeyQ'), 'a'],
            ['Dvorak ;', of(';', 'KeyZ'), ';'],
            ['Dvorak \'', of('\'', 'KeyQ'), '\''],
            ['Dvorak .', of('.', 'KeyE'), '.'],
            ['Dvorak ,', of(',', 'KeyW'), ','],
            ['Dvorak Ctrl+,', of(',', 'KeyW', { ctrlKey: true }), 'ctrl+,'],
            ['Cyrillic я', of('\u044f', 'KeyZ', { ctrlKey: true }), 'ctrl+z'],
            ['Greek σ', of('\u03c3', 'KeyS'), 's'],
            ['Mac Option+F', of('\u0192', 'KeyF', { altKey: true }), 'alt+f'],
            ['Mac Option+W', of('\u2211', 'KeyW', { altKey: true }), 'alt+w'],
            ['AZERTY é', of('\u00e9', 'Digit2'), '2'],
            ['AZERTY Shift+2', of('2', 'Digit2', { shiftKey: true }), 'shift+2'],
            ['QWERTY ?', of('?', 'Slash', { shiftKey: true }), '?'],
        ].filter(([, got, wanted]) => got !== wanted).map(([what, got, wanted]) => `${what}: ${got}, not ${wanted}`);
    });
    step('a symbol is the character typed, a foreign letter its key', combos.length === 0, combos.join('; '));
    await layoutKey(page, { key: ',', code: 'KeyM' });
    step('AZERTY comma does not start SAM', (await editor(page)).mode !== 'magic', (await editor(page)).mode);
    await layoutKey(page, { key: '?', code: 'KeyM', shiftKey: true });
    step('AZERTY ? opens the card', await page.locator('#shortcuts-card').isVisible());
    await press(page, 'Escape');
    await visit(page, `${BASE}/settings/shortcuts`);
    await page.locator('[data-shortcut="view.grid"] button').first().click();
    await page.waitForSelector('dialog.vf-record:modal');
    await layoutKey(page, { key: ';', code: 'KeyZ' });
    step('the key recorder reads the character too', (await page.locator('.vf-record__input').inputValue()) === ';',
        await page.locator('.vf-record__input').inputValue());
    await press(page, 'Escape');
    await openVideo(page, 'FieldsVideo');
    const before = (await video(page)).events;
    await layoutKey(page, { key: ',', code: 'KeyM' });
    await settled(page);
    step('AZERTY comma marks no event', (await video(page)).events === before);
});

await fresh('keys of a video with several tasks', async () => {
    const name = await videoProject('VideoKeys', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    const page = owner;
    const document = await call(page, 'GET', `/projects/${name}/schema`);
    delete document.version;
    document.tasks.push({ key: 'door', name: 'Door', type: 'event', classes: [{ name: 'box' }, { name: 'opens' }] });
    document.tasks[0].classes[0].hotkey = 'c';
    await call(page, 'PUT', `/projects/${name}/schema`, { document });
    await openVideo(page, name);
    step('a class shares its name with one of another task and keeps its key',
        (await page.locator('.class-tag[data-class="box"] kbd').textContent()) === 'C',
        await page.locator('.class-tag[data-class="box"] kbd').textContent());
    await press(page, '2');
    const was = (await video(page)).cls;
    await press(page, 'c');
    step('which picks it', (await video(page)).cls !== was && [was, (await video(page)).cls].includes('box'), `${was} ${(await video(page)).cls}`);
    const set = async (hotkey, taskKey, cls) => {
        const doc = await call(page, 'GET', `/projects/${name}/schema`);
        delete doc.version;
        doc.tasks.find((t) => t.key === taskKey).classes.find((c) => c.name === cls).hotkey = hotkey;
        refused.add(`PUT /api/v1/projects/${name}/schema`);
        const answer = await call(page, 'PUT', `/projects/${name}/schema`, { document: doc });
        refused.delete(`PUT /api/v1/projects/${name}/schema`);
        return answer.detail ?? 'accepted';
    };
    const event = await set('m', document.tasks[0].key, 'van');
    step('M stays the event key beside an event task', /Mark an event/.test(event), event);
    const unreachable = await set('v', 'door', 'opens');
    step('a class no key can pick takes none', /only those have a key/.test(unreachable), unreachable);
    await press(page, 'm');
    step('and M marks an event', await eventually(async () => (await video(page)).events === 1));
    // Left before it is saved, the page would ask.
    await chipSays(page);
    await visit(page, `${BASE}/projects/${name}/settings`);
    const keys = await page.evaluate(() => [...document.querySelectorAll('[data-class-key]')].map((b) => b.dataset.classKey));
    step('the builder offers keys only where they act', same(keys.sort(), ['box', 'van'].map((cls) => `${document.tasks[0].key}/${cls}`)), keys.join());
});

/** Undo and redo select nothing by themselves: a class picked next would rename it. */
await fresh('what undo leaves selected', leavingEdits(async () => {
    const page = owner;
    const name = await project('Undone', { setup_type: 'Multi-task', tasks: [
        task('box', ['car', 'van', 'dog'], 'Boxes'), task('polyline', ['kerb', 'line'], 'Lines')] });
    await write(name, 'shot_1.png', [...BOXES.map((box) => ({ ...box, task: 'box' })),
        { label: 'kerb', task: 'polyline', points: [[120, 400], [280, 420], [400, 500]] }]);
    await openEditor(page, name);
    const chosen = async () => (await editor(page)).selected;
    const labels = async () => (await editor(page)).labels.join();
    await choose(page, 0);
    await press(page, 'Control+d', 'Control+z');
    step('undoing a copy leaves nothing selected', await chosen() === null && await labels() === 'car,van,kerb', JSON.stringify(await chosen()));
    await press(page, '3');
    step('so a class picked next renames none', await labels() === 'car,van,kerb', await labels());
    await press(page, 'Control+y');
    step('nor does redo select one', await chosen() === null && await labels() === 'car,van,kerb,car', JSON.stringify(await chosen()));
    await press(page, 'Control+z');
    await choose(page, 0);
    const { x } = await chosen();
    await press(page, '3', 'Control+ArrowRight', 'Control+ArrowRight');
    const moved = (await chosen()).x;
    await press(page, 'Control+z', 'Control+z');
    step('a shape the person selected stays so through undo', moved > x && (await chosen())?.x === x && (await chosen()).label === 'dog',
        `${x} ${moved} ${JSON.stringify(await chosen())}`);
    await press(page, 'Control+z');
    step('its class too', (await chosen())?.label === 'car' && await labels() === 'car,van,kerb', JSON.stringify(await chosen()));
    await press(page, 'Control+y', 'Control+y');
    step('and through redo', (await chosen())?.label === 'dog' && (await chosen()).x > x, JSON.stringify(await chosen()));

    const head = async () => (await page.locator('.vf-attr-mode__head').innerText()).replace(/\s+/g, ' ');
    await clearFocus(page);
    await press(page, 'a');
    await page.locator('.vf-attr-mode').waitFor();
    await press(page, 'Alt+2');
    step('attribute mode goes on with the first object of another task', /kerb #1.*1 of 1/.test(await head()), await head());
    await press(page, 'Alt+1');
    step('and back', /dog #1.*1 of 2/.test(await head()), await head());
    await press(page, 'Escape');
    const { zoom, fit } = await editor(page);
    step('and leaves with the whole picture in view', Math.abs(zoom - fit) < 1e-6, `${zoom} ${fit}`);
    await press(page, 'Alt+2');
    step('outside the mode another task selects none', await chosen() === null, JSON.stringify(await chosen()));

    const clip = await videoProject('VideoUndone', { setup_type: 'Video Detection', classes: ['box', 'van'] });
    await openVideo(page, clip);
    await press(page, '1');
    for (const [from, to] of [[[-120, -80], [-50, -20]], [[60, 40], [130, 100]]]) {
        await press(page, 'r');
        await drag(page, '#video-canvas', from, to);
    }
    const held = () => page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        return editor.annotations.indexOf(editor.selected);
    });
    await press(page, 'Control+z');
    step('a video selects none after undo', await held() === -1, String(await held()));
    await press(page, 'Control+y', 's');
    await clickAt(page, '#video-canvas', [-85, -50]);
    const first = await held();
    await press(page, 'Control+z', 'Control+y');
    step('and keeps what the person selected', first === 0 && await held() === 0, `${first} ${await held()}`);
}));

await fresh('attribute mode beside drawing and predictions', async () => {
    const name = await project('Shapes', { setup_type: 'Segmentation', classes: ['car', 'van'] });
    const document = await call(owner, 'GET', `/projects/${name}/schema`);
    delete document.version;
    for (const cls of document.tasks[0].classes) cls.attributes = [{ key: 'occluded', type: 'bool', hotkey: '1' }];
    await call(owner, 'PUT', `/projects/${name}/schema`, { document });
    const outline = (x, y) => [x, y, x + 150, y, x + 150, y + 100, x, y + 100];
    await write(name, 'shot_1.png', [{ label: 'car', segmentation: outline(120, 160) }]);
    await call(owner, 'PUT', `/projects/${name}/images/shot_1.png/predictions`, {
        predictions: [{ label: 'van', segmentation: outline(500, 300), confidence: 0.9 }] });
    const page = owner;
    await openEditor(page, name);
    const bar = page.locator('.vf-attr-mode');
    await press(page, 'a', 'p');
    await clickAt(page, '#labeling-canvas', [60, 60], [160, 60], [160, 140]);
    const drawing = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.draft?.points?.length ?? 0);
    const points = await drawing();
    await press(page, 'Escape');
    step('Esc drops the polygon being drawn, and the mode stays', points >= 3 && await drawing() === 0 && await bar.isVisible()
        && (await editor(page)).labels.length === 2, `${points} ${await drawing()} ${await bar.count()} ${(await editor(page)).labels}`);
    await press(page, 'Escape');
    step('the next Esc leaves the mode', await bar.count() === 0);
    await press(page, 'a');
    const at = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.findIndex((a) => a.isPreannotation));
    await choose(page, at);
    await press(page, '1');
    const set = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => Boolean(a.attributes?.occluded)));
    step('a selected prediction is not set from the mode', at >= 0 && set.every((v) => !v), `${at} ${set}`);
    await press(page, 'Escape');

    const clip = await videoProject('VideoShapes', { setup_type: 'Video Segmentation', classes: ['blob'] });
    const doc = await call(page, 'GET', `/projects/${clip}/schema`);
    delete doc.version;
    doc.tasks[0].classes[0].attributes = [{ key: 'occluded', type: 'bool', scope: 'frame', hotkey: '1' }];
    await call(page, 'PUT', `/projects/${clip}/schema`, { document: doc });
    await openVideo(page, clip);
    await press(page, '1', 'p');
    await clickAt(page, '#video-canvas', [-120, -80], [-40, -80], [-40, -20]);
    await press(page, 'Enter');
    step('a polygon is closed in the video', (await video(page)).objects === 1, JSON.stringify(await video(page)));
    await clickAt(page, '#video-canvas', [60, 60], [100, 60]);
    await press(page, 'Escape');
    step('two points are no outline: Esc lets them go', (await video(page)).drawing === 0 && (await video(page)).objects === 1,
        JSON.stringify(await video(page)));
    // The mode goes up to its object; the whole frame again leaves room to draw.
    await press(page, 'a', 'f', 'p');
    await clickAt(page, '#video-canvas', [40, 40], [140, 40], [140, 120]);
    const open = (await video(page)).drawing;
    await press(page, 'Enter');
    step('in attribute mode too, and the mode stays', open >= 3 && (await video(page)).objects === 2 && await bar.isVisible(),
        `${open} ${JSON.stringify(await video(page))} ${await bar.count()}`);
    await press(page, 'ArrowRight');
    await eventually(async () => (await video(page)).frame === 1);
    const empty = await eventually(() => bar.innerText(), (text) => /No objects/.test(text));
    step('an empty frame speaks of frames', /frame/i.test(empty) && !/image/i.test(empty), empty.replace(/\s+/g, ' '));
    await press(page, 'Escape');
});

await fresh('a side panel left folded', async () => {
    const page = owner;
    const folded = () => page.locator('#side-panel.is-folded').count().then(Boolean);
    const boxes = await project('Folded', { setup_type: 'Bounding Box', classes: ['one'] });
    const text = await project('FoldedLines', { setup_type: 'Text Recognition (OCR)', classes: ['title'] });
    await openEditor(page, text);
    step('a text project opens with it, to show the lines', !await folded());
    await page.click('#side-panel-fold');
    await openEditor(page, text);
    step('is folded when the page is opened again', await folded());
    await openEditor(page, boxes);
    step('in a project of boxes too', await folded());
    await page.click('.ma-rail-btn[data-pane="info"]');
    await openEditor(page, text);
    step('and open again once a part of it was opened', !await folded());
});

await fresh('OCR, keypoints and tasks', async () => {
    const page = owner;
    const known = problems.length;
    const text = await project('Lines', { setup_type: 'Text Recognition (OCR)', classes: ['title', 'price'] });
    await write(text, 'shot_1.png', [
        { label: 'title', bbox: [120, 100, 300, 60], text: 'One', reading_order: 1 },
        { label: 'price', bbox: [120, 300, 300, 60], text: 'Two', reading_order: 2 }]);
    const ocr = await call(page, 'GET', `/projects/${text}/schema`);
    delete ocr.version;
    ocr.tasks[0].classes[0].hotkey = 'q';
    refused.add(`PUT /api/v1/projects/${text}/schema`);
    const clash = structuredClone(ocr);
    clash.tasks[0].classes[0].hotkey = 'o';
    const answer = await call(page, 'PUT', `/projects/${text}/schema`, { document: clash });
    step('a text class cannot take the reading order key', /Reading order/.test(answer.detail ?? ''), JSON.stringify(answer).slice(0, 200));
    await call(page, 'PUT', `/projects/${text}/schema`, { document: ocr });
    await openEditor(page, text);
    await press(page, 'o');
    step('O takes the reading order tool', (await editor(page)).mode === 'order', (await editor(page)).mode);
    await press(page, 's');
    await choose(page, 1);
    await press(page, 'q');
    step('a class key relabels a line', same((await editor(page)).labels, ['title', 'title']), String((await editor(page)).labels));
    await press(page, 'Alt+ArrowUp');
    const order = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => [a.text, a.readingOrder]));
    step('Alt+Up reads it earlier', order.find(([line]) => line === 'Two')[1] < order.find(([line]) => line === 'One')[1], JSON.stringify(order));
    await press(page, 'Shift+H');
    const line = page.locator('#pane-text textarea, #pane-text input[type="text"]').first();
    await page.locator('.ma-rail-btn[data-pane="text"]').click();
    const labels = (await editor(page)).labels;
    await line.fill('');
    await line.pressSequentially('qo1?');
    step('a transcription is typed, not run', (await line.inputValue()) === 'qo1?' && same((await editor(page)).labels, labels)
        && (await editor(page)).mode === 'select', `${await line.inputValue()} ${(await editor(page)).labels}`);
    await clearFocus(page);

    const pose = await project('Poses', { setup_type: 'Multi-task', tasks: [
        { ...task('keypoints', ['person']) }, task('box', ['car', 'van']), task('classification', ['sunny', 'rainy'])] });
    const skeleton = { name: 'Three', points: [{ name: 'a' }, { name: 'b' }, { name: 'c' }], edges: [[0, 1], [1, 2]], flip: [] };
    await call(page, 'PUT', `/projects/${pose}/classes/person/schema`, { attributes: [], skeleton, hotkey: 'q' });
    await openEditor(page, pose);
    await press(page, 'q', 'k');
    step('a keypoint class has a key', (await editor(page)).selectedClass === 'person' && (await editor(page)).mode === 'keypoints',
        JSON.stringify(await editor(page)));
    await press(page, 'o');
    await clickAt(page, '#labeling-canvas', [-60, -60]);
    await press(page, 'n');
    await clickAt(page, '#labeling-canvas', [60, 60]);
    await press(page, 'Escape');
    const joints = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => a.keypoints?.map((k) => k[2])));
    step('O places one occluded, N skips the next', same(joints, [[1, 0, 2]]), JSON.stringify(joints));
    await press(page, 'Alt+2');
    step('Alt+2 is the second task', (await editor(page)).task === 'box');
    step('whose classes have the digits', (await page.locator('.class-tag[data-class="van"] kbd').textContent()) === '2');
    await press(page, 'Alt+3', '1');
    step('the third sets the image’s class', (await editor(page)).labels.includes('sunny'), String((await editor(page)).labels));
    step('where Select still picks the other tasks’ shapes', await page.locator('#select-mode').isVisible());
    await press(page, 'Control+z');

    await openVideo(page, 'VideoPose');
    const { id } = await video(page);
    await press(page, '1', 'Control+k');
    await page.keyboard.type('keypoints');
    await press(page, 'Enter');
    await eventually(async () => (await video(page)).mode === 'keypoints');
    await clickAt(page, '#video-canvas', [-40, -40]);
    await press(page, 'o');
    step('O is the occluded key while a pose is placed, not the range', await page.evaluate(async () =>
        (await import('/dev/js/video.js')).editor.range === null));
    await press(page, 'n');
    await clickAt(page, '#video-canvas', [40, 40]);
    await press(page, 'Enter');
    const posed = await page.evaluate(async () => (await import('/dev/js/video.js')).editor.annotations.at(-1)?.keypoints?.map((k) => k[2]));
    step('a video pose is placed from the keyboard too', posed?.[0] === 1 && posed[1] === 0 && posed[2] === 2, JSON.stringify(posed));
    await press(page, 'Control+z');
    await settled(page);
    await call(page, 'DELETE', `/projects/VideoPose/annotations?video_id=${id}`);
    await openVideo(page, 'VideoPose');
    expected(known, /beforeunload/);
});

await finish();
