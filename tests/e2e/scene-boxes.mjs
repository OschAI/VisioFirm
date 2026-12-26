/**
 * The 3D scene workspace in a real browser: several boxes, scenes and files.
 *
 * The rail and the keys undo, duplicate and delete; the box tool's "Add a
 * shape" carries a box to click down, a second box can be made inside a first,
 * and each is selected where it is clicked; "Fit to points" tightens a box;
 * moving between scenes lets go of the last one's GPU buffers; a scan tilted in
 * its file is seen level and still boxes cleanly, its box stored and exported
 * in the file's coordinates; a scene imported through the dialog opens.
 *
 * Expects `tests/e2e/serve.py` running with its `Room3D` project.
 */
import { inflateRawSync } from 'node:zlib';
import { BASE, call, chipSays, finish, session, step } from './keyboard-lib.mjs';
import {
    PROJECT, atCrate, backAt, boxCount, boxedCrate, cameraUp, canvas, centreOf, degreesApart, distance, drafts, drawn, field, isCrate, movedFrom, onScreen, oneClick,
    page, savesSince, settle, shot, size, snap, stored, storedBoxes,
} from './scene-lib.mjs';
import { eventually, hold, settled } from './waits.mjs';

// Its modules are those of /dev/js/, which scene-lib.mjs looks into.

await session('copied, deleted and taken back', async () => {
    const crate0 = await boxedCrate();
    await page.mouse.move(canvas.x + 5, canvas.y + 5);
    const before = await centreOf();

    // Duplicate, by the rail and by Ctrl+D; delete by the key.
    const count = await boxCount();
    await page.click('#duplicate-btn');
    await eventually(boxCount, (n) => n === count + 1);
    const apart = distance(await centreOf(), before);
    step('the duplicate button copies the box beside it', (await boxCount()) === count + 1 && apart > 0.3,
        `${count} -> ${await boxCount()} boxes, ${apart.toFixed(2)} m apart`);
    await page.keyboard.press('Control+d');
    await eventually(boxCount, (n) => n === count + 2);
    step('Ctrl+D copies it again', (await boxCount()) === count + 2);
    await page.keyboard.press('Delete');
    await eventually(boxCount, (n) => n === count + 1);
    step('Delete removes the selected box', (await boxCount()) === count + 1);
    await page.click('#delete-btn');
    await settle();
    step('nothing selected, the delete button removes nothing', (await boxCount()) === count + 1);
    await page.click('#undo-btn');
    await drawn();
    await page.click('#undo-btn');
    await drawn();
    await eventually(boxCount, (n) => n === count + 1);
    step('undo brings back what was deleted and duplicated, in turn', (await boxCount()) === count + 1);
    await page.keyboard.press('Control+z');
    await drawn();
    await eventually(boxCount, (n) => n === count);
    step('back to the one box', (await boxCount()) === count);

    // A second box where one already stands: the one-click tool boxes the crate
    // again inside its box, rather than selecting that box.
    await page.click('#magic-mode');
    await oneClick(crate0, count + 1);
    // The camera was put back with Space after a drag: the click lands where it was
    // aimed, on the crate's top, not wherever the drag's momentum carried the view.
    step('two boxes can be made on one object of a scene', (await boxCount()) === count + 1 && isCrate(await size()),
        (await size()).map((v) => v.toFixed(3)).join(' x '));

    // Fit to points: the crate's second box grown and turned is tightened back onto it.
    await page.fill('#box3d-width', '0.7');
    await page.locator('#box3d-width').dispatchEvent('change');
    await page.click('#box3d-fit');
    const refit = await eventually(size, isCrate);
    step('Fit to points tightens it back onto the crate', isCrate(refit),
        `${refit.map((v) => v.toFixed(3)).join(' x ')} m`);
    await page.keyboard.press('Delete');
    await eventually(boxCount, (n) => n === count);
});

await session('keys faster than the screen', async () => {
    await boxedCrate();
    // All of it before the next frame, as on a machine that draws slowly.
    const run = (...ids) => page.evaluate(async (actions) => {
        const { editor: g } = await import('/dev/js/editor.js');
        const { runAction } = await import('/dev/js/ui/keyboard/actions.js');
        const places = () => g.annotations.map((a) => a.box3d.cx + a.box3d.cy + a.box3d.cz);
        const before = places();
        for (const action of actions) runAction(action);
        const after = places();
        return { count: after.length, moved: before.map((place, i) => place !== after[i]), chosen: g.annotations.indexOf(g.selected) };
    }, ids);
    const copied = await run('edit.duplicate', 'object.nudge_down');
    step('a copy moved at once is there, and the box it is of stays', copied.count === 2 && !copied.moved[0] && copied.chosen === 1, JSON.stringify(copied));
    await drawn();
    await page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        g.select(g.annotations[0]);
        document.getElementById('box3d-delete').click();
    });
    const left = await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.length);
    step('the box selected last is the one deleted', left === 1, JSON.stringify(left));
    await page.keyboard.press('Control+z');
    await drawn();
    await page.evaluate(async () => { const { editor: g } = await import('/dev/js/editor.js'); g.select(null); });
    await drawn();
    const picked = await page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        const { runAction } = await import('/dev/js/ui/keyboard/actions.js');
        g.select(g.annotations[1]);
        const places = () => g.annotations.map((a) => a.box3d.cx + a.box3d.cy + a.box3d.cz);
        const before = places();
        runAction('object.nudge_down');
        return before.map((place, i) => place !== places()[i]);
    });
    step('a box moved as soon as it is selected moves, alone', JSON.stringify(picked) === '[false,true]', JSON.stringify(picked));
    await chipSays(page);
});

await session('another class for the box', async () => {
    await boxedCrate();
    const label = () => page.locator('#view3d-label').innerText();
    const says = async (what, wanted) => step(what, await eventually(label, (text) => text === wanted) === wanted, await label());
    await says('the panel names the class of the box', 'crate');
    await page.locator('#class-tags-container .class-tag-label', { hasText: 'drum' }).click();
    await says('and the one it is given', 'drum');
    await page.keyboard.press('Control+z');
    await says('undone, the one before', 'crate');
    await page.keyboard.press('Control+Shift+z');
    await says('done again, the new one', 'drum');
    await chipSays(page);
    const [box] = await stored('room0.ply');
    await call(page, 'PUT', `/projects/${PROJECT}/images/room0.ply/annotations`, { draft: true, annotations: [{ ...box, label: 'crate' }] });
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: 'update_annotation' } })));
    await page.locator('.vf-note', { hasText: 'The assistant changed this project' }).getByRole('button', { name: 'Reload' }).click();
    await settled(page);
    const read = await label();
    await page.mouse.click(...Object.values(await atCrate()));
    await says('changed by the assistant and read again, selected it is that one', 'crate');
    step('never the class of before', read !== 'drum', read);
});

await session('a box added and selected', async () => {
    const crate0 = await boxedCrate();
    const count = await boxCount();
    const up0 = await cameraUp();

    // The 3D box tool opens its flyout to its left; "Add a shape" carries a box
    // under the pointer, standing on what is under it, until a click puts it down.
    await page.click('#box3d-mode');
    const tool = await page.locator('#box3d-mode').boundingBox();
    const flyout = await page.locator('#box3d-flyout .vf-popover__panel').boundingBox();
    step('the 3D box tool opens a flyout to its left', flyout !== null && flyout.x + flyout.width <= tool.x + 1
        && Math.abs(flyout.y - tool.y) < tool.height, flyout ? `${flyout.x + flyout.width} vs ${tool.x}` : 'not shown');
    await page.click('#box3d-add');
    step('"Add a shape" closes it and carries a box', await page.locator('#box3d-flyout .vf-popover__panel').isHidden()
        && await page.locator('#view3d-stage.is-adding').count() === 1);
    const floor = await onScreen('room0.ply', [-1.5, 1.5, 0.0]);
    await page.mouse.move(floor.x - 30, floor.y);
    await page.mouse.move(floor.x, floor.y, { steps: 4 });
    await settle();
    await snap('5-add-a-shape');
    const savesBeforeAdding = drafts.length;
    await page.mouse.click(floor.x, floor.y);
    const savedAdding = await savesSince(savesBeforeAdding);
    const added = await centreOf();
    const [addedLength, addedWidth, addedHeight] = await size();
    // Its bottom on the floor, under where it was clicked: its middle half its height above.
    const onFloor = [-1.5 + up0[0] * addedHeight / 2, 1.5 + up0[1] * addedHeight / 2, up0[2] * addedHeight / 2];
    step('a click puts it down there as a new, selected box', (await boxCount()) === count + 1
        && distance(added, onFloor) < 0.1 && (await page.locator('#view3d-label').innerText()) === 'crate',
        `${added.map((v) => v.toFixed(2)).join(', ')}, ${distance(added, onFloor).toFixed(3)} m off`);
    step('the size of the class\'s last box', isCrate([addedLength, addedWidth, addedHeight]),
        `${[addedLength, addedWidth, addedHeight].map((v) => v.toFixed(2)).join(' x ')} m`);
    step('saved once', savedAdding === 1, `${savedAdding} saves`);
    step('and the pointer stops carrying one', await page.locator('#view3d-stage.is-adding').count() === 0);
    await page.click('#box3d-mode');
    await page.click('#box3d-add');
    await page.keyboard.press('Escape');
    await page.mouse.click(floor.x + 40, floor.y);
    await settle();
    step('Escape drops a carried box: the next click adds nothing', (await boxCount()) === count + 1
        && await page.locator('#view3d-stage.is-adding').count() === 0);
    // Selecting, with two boxes in the scene: the crate's, and the one just
    // added on the floor. A click picks the box whose faces it lands on.
    const label = () => page.locator('#view3d-label').innerText();
    const selectedNear = async (point) => (await label()) === 'crate' && distance(await centreOf(), point) < 0.05;
    const empty = await onScreen('room0.ply', [1.8, -2.2, 0.0]);
    const clickAt = async (at, button = 'left') => {
        await page.mouse.click(at.x, at.y, { button });
        await settle();
    };
    await clickAt(crate0);
    const crateCentre0 = await centreOf();
    step('with the 3D box tool, a click on a box selects it', (await boxCount()) === count + 1
        && isCrate(await size()) && distance(crateCentre0, added) > 0.5);
    await clickAt(floor);
    step('and a click on the second box selects that one', await selectedNear(added));
    await clickAt(empty);
    step('a click on empty space selects nothing', (await label()) === 'none selected');
    await clickAt(floor, 'right');
    step('a right click on the second box selects it too', await selectedNear(added));
    await page.click('#select-mode');
    await clickAt(crate0);
    step('the select tool selects the first box with a click', await selectedNear(crateCentre0));
    await clickAt(floor, 'right');
    step('and the second with a right click', await selectedNear(added));
    await clickAt(empty);
    step('and clears the selection on empty space', (await label()) === 'none selected');
    await clickAt(floor);
    const bothBefore = await storedBoxes();
    const beforeDrag = await shot();
    await page.mouse.move(floor.x, floor.y);
    await page.mouse.down();
    await page.mouse.move(floor.x + 120, floor.y - 60, { steps: 2 });
    await page.mouse.up();
    step('a drag over the selected box still only moves the camera', await movedFrom(beforeDrag) && bothBefore === await storedBoxes()
        && await selectedNear(added));
    await page.keyboard.press('Space');
    await backAt(beforeDrag);
    await page.keyboard.press('Delete');
    await eventually(boxCount, (n) => n === count);
});

await session('read again while it is saved', async () => {
    await boxedCrate();
    const saving = await hold(page, '**/images/room0.ply/annotations*', { method: 'PUT' });
    await page.keyboard.press('Control+d');
    await eventually(boxCount, (n) => n === 2);
    await page.keyboard.press('Control+s');
    await saving.asked;
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: 'undo' } })));
    await page.locator('.vf-note', { hasText: 'The assistant changed this project' }).getByRole('button', { name: 'Reload' }).click();
    await settled(page);
    const before = await boxCount();
    await saving.release();
    await chipSays(page);
    const now = [before, await boxCount(), (await stored('room0.ply')).length];
    step('the box being saved stays', now.join() === '2,2,2', now.join());
});

await session('other scenes and files', async () => {
    await boxedCrate();

    // ------------------------------------------------------------ switching scenes
    const geometries = () => page.evaluate(() => Number(document.getElementById('view3d-stage').dataset.geometries));
    const waitLoaded = async (name) => {
        await page.waitForFunction((n) => document.getElementById('view3d-stage').dataset.scene === n, name,
                                   { timeout: 60000 });
    };
    await page.mouse.move(canvas.x + 5, canvas.y + 5);
    await page.keyboard.press('ArrowRight');
    await waitLoaded('room1.ply');
    step('the right arrow opened the next scene',
        await page.evaluate(() => document.getElementById('view3d-stage').dataset.scene) === 'room1.ply');
    step('the boxes were saved as a draft on leaving the scene', drafts.length > 0 && drafts.every(Boolean),
        `${drafts.length} saves`);
    const saved0 = await eventually(() => stored('room0.ply'), (boxes) => boxes.length === 1);
    step('the box is stored with the scene', saved0.length === 1 && isCrate([saved0[0].box3d.length, saved0[0].box3d.width, saved0[0].box3d.height]),
        JSON.stringify(saved0[0]?.box3d ?? null));

    // A scan saved by a tilted depth camera: seen level on its floor, and one click still boxes the crate.
    step('a tilted camera scan is levelled on its floor',
        (await page.locator('#scene-info').innerText()).includes('levelled'), await page.locator('#scene-info').innerText());
    const pitch = 25 * Math.PI / 180;
    // The floor's normal in that file: the room's +z, as the tipped camera recorded it.
    const floorNormal = [0, -Math.cos(pitch), -Math.sin(pitch)];
    const up1 = await cameraUp();
    step('the camera stands on the floor\'s normal', degreesApart(up1, floorNormal) < 3,
        `${degreesApart(up1, floorNormal).toFixed(2)} degrees off`);
    const camera = ([x, y, z]) => {
        const [cx, cy, cz] = [-y, -z, x];
        return [cx, Math.cos(pitch) * cy - Math.sin(pitch) * cz, Math.sin(pitch) * cy + Math.cos(pitch) * cz];
    };
    const crate1 = await onScreen('room1.ply', camera([1.0, 0.5, 0.5]));
    const answered = await oneClick(crate1, 1);
    const tilted = await size();
    step('and one click there boxes the crate, upright', answered === 200 && isCrate(tilted)
        && Math.abs(await field('box3d-pitch')) < 0.5 && Math.abs(await field('box3d-roll')) < 0.5,
        `${tilted.map((v) => v.toFixed(3)).join(' x ')} m`);
    const crateCentre = camera([1.0, 0.5, 0.25]);
    const centre1 = [await field('box3d-cx'), await field('box3d-cy'), await field('box3d-cz')];
    step('its centre is in the file\'s own coordinates', Math.hypot(...centre1.map((v, i) => v - crateCentre[i])) < 0.03,
        `${centre1.map((v) => v.toFixed(3)).join(', ')}`);
    await snap('4-tilted-scan');

    // What the GPU holds with both scenes' boxes in place, then after going back and forth.
    await page.click('#prev-image-btn');
    await waitLoaded('room0.ply');
    await page.click('#next-image-btn');
    await waitLoaded('room1.ply');
    const second = await geometries();
    const counts = [];
    for (let i = 0; i < 3; i++) {
        await page.click('#prev-image-btn');
        await waitLoaded('room0.ply');
        await page.click('#next-image-btn');
        await waitLoaded('room1.ply');
        counts.push(await geometries());
    }
    step('switching scenes does not grow GPU memory', counts.every((c) => c === second),
        `${second} geometries, then ${counts.join(', ')}`);

    // ------------------------------------------------------------ import and export
    await page.click('#viewport-btn-annotation');
    await page.click('#import-images-btn');
    const header = 'ply\nformat ascii 1.0\nelement vertex 4000\nproperty float x\nproperty float y\nproperty float z\nend_header\n';
    const rows = Array.from({ length: 4000 }, (_, i) => `${(i % 40) / 10} ${Math.floor(i / 40) / 10} ${(i % 7) / 50}`);
    await page.setInputFiles('#import-images-zone [data-files]',
        [{ name: 'hand.ply', mimeType: 'application/octet-stream', buffer: Buffer.from(header + rows.join('\n') + '\n') }]);
    await page.waitForFunction(() => !document.querySelector('#import-images-form button[type="submit"]').disabled, null, { timeout: 60000 });
    await page.click('#import-images-form button[type="submit"]');
    const imported = page.locator('#image-grid .vb-cell[data-tip="hand.ply"]');
    await imported.waitFor({ timeout: 60000 });
    await imported.click();
    await waitLoaded('hand.ply');
    step('an imported PLY is converted and opens', (await page.locator('#scene-info').innerText()).startsWith('4,000 points'),
        await page.locator('#scene-info').innerText());
    await page.click('#viewport-btn-annotation');
    step('and the grid shows it once it is drawn', await eventually(() => imported.locator('.vb-thumb').evaluate((img) =>
        img.complete && img.naturalWidth > 1 && !img.parentElement.classList.contains('is-converting'))));

    /** One file out of a ZIP: walk its local headers, which carry the sizes when the archive is not streamed. */
    const unzip = (zip, wanted) => {
        for (let at = 0; zip.readUInt32LE(at) === 0x04034b50;) {
            const method = zip.readUInt16LE(at + 8), size = zip.readUInt32LE(at + 18);
            const nameLength = zip.readUInt16LE(at + 26), extra = zip.readUInt16LE(at + 28);
            const name = zip.toString('utf8', at + 30, at + 30 + nameLength);
            const body = zip.subarray(at + 30 + nameLength + extra, at + 30 + nameLength + extra + size);
            if (name === wanted) return (method === 8 ? inflateRawSync(body) : body).toString('utf8');
            at += 30 + nameLength + extra + size;
        }
        return null;
    };
    const archive = await page.request.post(`${BASE}/api/v1/projects/${PROJECT}/exports`, {
        data: { format: 'KITTI_3D', split_choices: ['train'], split_ratios: { train: 100 } },
    });
    const zip = await archive.body();
    const frames = JSON.parse(unzip(zip, 'scenes.json') ?? '{}');
    step('KITTI export carries the labels and the scene frames', archive.status() === 200
        && unzip(zip, 'train/label_2/room0.txt') !== null && 'room1.ply' in frames, `${archive.status()}`);
    const kept = await stored('room1.ply');
    step('and each box exactly as stored, in the file\'s coordinates', kept.length === 1
        && JSON.stringify(frames['room1.ply'].boxes.map(({ label, ...box }) => box)) === JSON.stringify(kept.map((a) => a.box3d))
        && Math.hypot(kept[0].box3d.cx - crateCentre[0], kept[0].box3d.cy - crateCentre[1], kept[0].box3d.cz - crateCentre[2]) < 0.03,
        JSON.stringify(frames['room1.ply']?.boxes ?? null));
});

await finish();
