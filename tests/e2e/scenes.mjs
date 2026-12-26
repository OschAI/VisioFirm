/**
 * The 3D scene workspace in a real browser: one scene and one box.
 *
 * A scene project is the editor every project has, with the 3D view of a 3D
 * Bounding Box project for its canvas: the same tool rail, shortcuts and undo.
 * A scene streams in behind the VisioFirm loader, preview first, drawn in its
 * file's own coordinates with the camera stood on its floor; the one-click
 * tool boxes the object clicked, not the room; the top, side and front views
 * turn the camera when clicked, and their oriented-box handles resize and
 * turn the box, each drag one undo step and one save; a drag in the view,
 * even from a box, only ever moves the camera; the keys nudge and turn; and
 * nothing is drawn while nothing changes.
 *
 * Expects `tests/e2e/serve.py` running with its `Room3D` project.
 */
import { finish, session, step } from './keyboard-lib.mjs';
import { coloured, lit, pictureOf } from './pixels.mjs';
import {
    apartDegrees, atCrate, backAt, boxCount, boxedCrate, cameraUp, canvas, centreOf, degreesApart, distance, drafts, drawn, field, isCrate, movedFrom, oneClick, openProject,
    openScene, page, savesSince, settle, shot, size, snap, storedBoxes,
} from './scene-lib.mjs';
import { eventually, nothingFor } from './waits.mjs';

await session('one box and the camera', async () => {
    await openProject();

    // ------------------------------------------------------------ the editor
    const RAIL = ['box3d-mode', 'magic-mode', 'select-mode', 'undo-btn', 'delete-btn', 'duplicate-btn', 'grid-btn',
                  'reset-view', 'zoom-in-btn', 'zoom-out-btn', 'save-btn', 'prev-image-btn', 'next-image-btn'];
    const rail = await page.evaluate((ids) => ids.filter((id) => !document.getElementById(id)), RAIL);
    step('the tool rail of a 3D Bounding Box project is all there', rail.length === 0,
        rail.length ? `missing ${rail.join(', ')}` : `${RAIL.length} buttons`);
    step('the one-click tool is the one in hand', await page.locator('#magic-mode.active').count() === 1);
    step('there is no image/depth switch', await page.locator('.view-switch-btn').count() === 0);

    // Every text and width the loader shows, from before the scene is opened.
    await page.evaluate(() => {
        window.loaderLog = [];
        new MutationObserver(() => {
            const root = document.getElementById('scene-loader');
            window.loaderLog.push({
                hidden: root.hidden,
                text: root.querySelector('.scene-loader__text').textContent,
                width: root.querySelector('.scene-loader__bar span').style.width,
            });
        }).observe(document.getElementById('scene-loader'), { attributes: true, subtree: true, childList: true, characterData: true });
    });
    // At the speed of a real network: on this machine the whole file can arrive before the preview is drawn.
    const network = await page.context().newCDPSession(page);
    const speed = (bytesPerSecond) => network.send('Network.emulateNetworkConditions',
        { offline: false, latency: 0, downloadThroughput: bytesPerSecond, uploadThroughput: -1 });
    await speed(2_000_000);
    await openScene();
    await speed(-1);
    const log = await page.evaluate(() => window.loaderLog);
    const shown = log.filter((entry) => !entry.hidden);
    step('the VisioFirm loader shows in the view', await page.locator('#scene-loader .vf-loader').count() === 1
        && shown.length > 0, `${shown.length} updates`);
    step('with the bytes counted as they arrive', shown.some((entry) => / [KMG]?B of /.test(entry.text)),
        shown.map((entry) => entry.text).filter((t) => / of /.test(t)).slice(-1)[0] ?? '');
    step('the preview is drawn before the rest has arrived', shown.some((entry) => /Full detail/.test(entry.text)));
    step('and the loader is gone once all of it is in', await page.locator('#scene-loader').isHidden());

    const points = await lit(page, await shot());
    step('the points are drawn', points > 0.02, `${(points * 100).toFixed(1)}% of the view lit`);
    await snap('1-scene');
    const up0 = await cameraUp();
    step('a +z-up scan is seen with +z up', degreesApart(up0, [0, 0, 1]) < 1, JSON.stringify(up0));

    // ------------------------------------------------------------ one click
    await page.locator('#class-tags-container .class-tag-label').first().click();
    const crate0 = await atCrate();
    const answered = await oneClick(crate0, 1);
    const fitted = await size();
    step('one click boxes the crate, not the room', answered === 200 && isCrate(fitted),
        `${fitted.map((v) => v.toFixed(3)).join(' x ')} m`);
    step('the new box is selected, in its class', (await page.locator('#view3d-label').innerText()) === 'crate');
    // They are shown with the frame that draws them; the class above changes with the selection, before it.
    const viewsShown = () => page.locator('.box-view:not([hidden])').count();
    step('the top, side and front views open on it', await eventually(viewsShown, (count) => count === 3) === 3);
    await snap('2-one-click');

    // ------------------------------------------------------------ the camera
    const boxBefore = JSON.stringify(await size()) + await field('box3d-cx');
    const boxesBefore = await storedBoxes();
    await settle();
    const atRest = await shot();
    // Each move is drawn, and the camera glides on for a hundred frames: slow without a GPU, so few moves,
    // and no waiting for the glide to end.
    // The mouse is the camera's, even when the drag starts on the box.
    const dragFromCrate = async (button) => {
        await page.mouse.move(crate0.x, crate0.y);
        await page.mouse.down({ button });
        await page.mouse.move(canvas.x + canvas.width * 0.85, canvas.y + canvas.height * 0.5, { steps: 2 });
        await page.mouse.up({ button });
    };
    await dragFromCrate('left');
    step('a drag that starts on the box orbits the camera', await movedFrom(atRest));
    step('and leaves the box alone', boxesBefore === await storedBoxes() && await boxCount() === 1);
    // Put back in between: what is left of the first drag's momentum is not the second's doing.
    await page.keyboard.press('Space');
    await backAt(atRest);
    await dragFromCrate('right');
    step('a right-drag on it pans the camera', await movedFrom(atRest));
    step('and does not move it either', boxesBefore === await storedBoxes());
    const menus = await page.evaluate(() => ['#view3d-stage > canvas', '#box-view-top'].map((selector) =>
        document.querySelector(selector).dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))));
    step('right-click shows no menu over the scene or its box views', menus.every((shown) => !shown), JSON.stringify(menus));
    await page.keyboard.press('Space');
    step('Space puts the camera back', await backAt(atRest));
    await page.click('#zoom-in-btn');
    await page.click('#zoom-in-btn');
    step('the zoom buttons move the camera', await movedFrom(atRest));
    await page.click('#reset-view');
    await backAt(atRest);

    // Clicking the top view turns the main camera to look down on the box.
    const top = await page.locator('#box-view-top').boundingBox();
    const beforeLook = await shot();
    await page.mouse.click(top.x + top.width / 2, top.y + 10);
    step('clicking the top view looks down on the box', await movedFrom(beforeLook));
    step('without changing it', boxBefore === JSON.stringify(await size()) + await field('box3d-cx'));
    await snap('3-top-view');
    await page.click('#reset-view');
    await backAt(beforeLook);
});

await session('one box, its views and its keys', async () => {
    await boxedCrate();
    const viewsShown = () => page.locator('.box-view:not([hidden])').count();
    await eventually(viewsShown, (count) => count === 3);
    const up0 = await cameraUp();
    const top = await page.locator('#box-view-top').boundingBox();

    // ------------------------------------------------------------ fitting in the views
    // The top view shows the box's width across and its length up the panel, and
    // its face has an oriented box's handles: the right edge's halfway along it,
    // the rotation handle 20 pixels above the top edge.
    const [widthBefore, lengthBefore, heightBefore] = [await field('box3d-width'), await field('box3d-length'), await field('box3d-height')];
    const centreBefore = await centreOf();
    const face = await page.evaluate(([w, len, rect]) => {
        const metresPerPixel = Math.max(w / rect.width, len / rect.height) * 1.6;
        return {
            right: rect.x + rect.width / 2 + w / 2 / metresPerPixel,
            middle: rect.y + rect.height / 2,
            rotation: rect.y + rect.height / 2 - len / 2 / metresPerPixel - 20,
        };
    }, [widthBefore, lengthBefore, top]);
    const handles = await page.evaluate(() => document.querySelectorAll('#box-view-top canvas.box-view-handles').length);
    // The oriented box's own colours: red dots on the corners and edges, the blue rotate button.
    const topShot = await pictureOf(page, top);
    const [red, blue] = [await coloured(page, 'red', topShot), await coloured(page, 'blue', topShot)];
    step('the top view draws the oriented-box handles: red dots, the blue rotate button', handles === 1
        && red > 100 && blue > 40, `${red} red, ${blue} blue pixels`);
    await page.mouse.move(face.right, face.middle);
    step('the right edge handle shows a resize pointer',
        await page.evaluate(() => document.getElementById('box-view-top').style.cursor) === 'ew-resize');
    let made;
    let saves = drafts.length;
    await page.mouse.down();
    await page.mouse.move(face.right + 30, face.middle, { steps: 3 });
    await page.mouse.up();
    made = await savesSince(saves);
    const widthAfter = await field('box3d-width');
    step('dragging the right edge in the top view widens the box', widthAfter > widthBefore + 0.05,
        `${widthBefore.toFixed(3)} -> ${widthAfter.toFixed(3)} m`);
    step('and changes nothing else about its size',
        Math.abs((await field('box3d-length')) - lengthBefore) < 1e-6 && Math.abs((await field('box3d-height')) - heightBefore) < 1e-6);
    step('its other side stays put: the centre moves half as far',
        Math.abs(distance(await centreOf(), centreBefore) - (widthAfter - widthBefore) / 2) < 0.01);
    step('the drag is saved once, when let go', made === 1, `${made} saves`);
    await page.keyboard.press('Control+z');
    await drawn();
    step('Ctrl+Z undoes it', Math.abs((await field('box3d-width')) - widthBefore) < 1e-6);

    const yawBefore = await field('box3d-yaw');
    await page.mouse.move(top.x + top.width / 2, face.rotation);
    step('the rotation handle shows a grab pointer',
        await page.evaluate(() => document.getElementById('box-view-top').style.cursor) === 'grab');
    saves = drafts.length;
    await page.mouse.down();
    await page.mouse.move(top.x + top.width / 2 + 50, face.middle - 25, { steps: 3 });
    const yawMidway = await field('box3d-yaw');
    await page.mouse.up();
    made = await savesSince(saves);
    const yawAfter = await field('box3d-yaw');
    step('dragging the rotation handle in the top view turns its yaw', Math.abs(yawAfter - yawBefore) > 5,
        `${yawBefore} -> ${yawAfter} degrees`);
    step('about the vertical only, its size kept', Math.abs(await field('box3d-pitch')) < 0.5
        && Math.abs(await field('box3d-roll')) < 0.5 && Math.abs((await field('box3d-width')) - widthBefore) < 1e-6);
    step('the panel follows the turn while the handle is still held', Math.abs(yawMidway - yawBefore) > 5
        && Math.abs(yawMidway - yawAfter) < 1e-6);
    step('and is saved once too', made === 1, `${made} saves`);
    await snap('3b-turned-in-top-view');
    await page.click('#undo-btn');
    await drawn();
    step('the undo button turns it back', Math.abs((await field('box3d-yaw')) - yawBefore) < 1e-6);

    // The side view looks along the box's width, so its rotate button tips it: pitch, not yaw.
    const side = await page.locator('#box-view-side').boundingBox();
    const sideRotation = await page.evaluate(([len, h, rect]) => {
        const metresPerPixel = Math.max(len / rect.width, h / rect.height) * 1.6;
        return rect.y + rect.height / 2 - h / 2 / metresPerPixel - 20;
    }, [lengthBefore, heightBefore, side]);
    const [pitchBefore, rollBefore] = [await field('box3d-pitch'), await field('box3d-roll')];
    saves = drafts.length;
    await page.mouse.move(side.x + side.width / 2, sideRotation);
    await page.mouse.down();
    await page.mouse.move(side.x + side.width / 2 + 40, side.y + side.height / 2 - 30, { steps: 3 });
    await page.mouse.up();
    made = await savesSince(saves);
    const tipped = Math.abs((await field('box3d-pitch')) - pitchBefore) + Math.abs((await field('box3d-roll')) - rollBefore);
    step('the side view\'s rotate button tips the box, leaving its yaw', tipped > 5
        && Math.abs(apartDegrees(await field('box3d-yaw'), yawBefore)) < 0.5, `${tipped.toFixed(1)} degrees of pitch and roll`);
    step('saved once as well', made === 1, `${made} saves`);
    await snap('3c-tipped-in-side-view');
    await page.keyboard.press('Control+z');
    await drawn();
    step('and Ctrl+Z stands it up again', Math.abs((await field('box3d-pitch')) - pitchBefore) < 1e-6
        && Math.abs((await field('box3d-roll')) - rollBefore) < 1e-6);

    // ------------------------------------------------------------ keys
    await page.mouse.move(canvas.x + 5, canvas.y + 5);
    const before = await centreOf();
    await page.keyboard.press('Control+ArrowUp');
    const after = await centreOf();
    step('Ctrl+arrow nudges the box', distance(after, before) > 0.005);
    await page.keyboard.press('Control+Shift+ArrowUp');
    const raised = (await centreOf()).reduce((sum, v, i) => sum + (v - after[i]) * up0[i], 0);
    step('Ctrl+Shift+Up raises it, along the scene\'s up', raised > 0.005, `${(raised * 1000).toFixed(1)} mm`);
    const yawKey = await field('box3d-yaw');
    await page.keyboard.press('x');
    // Shown in (-180, 180]: a turn across 180 reads as -179.
    const turned = ((await field('box3d-yaw')) - yawKey + 540) % 360 - 180;
    step('X turns it by a degree', Math.abs(turned - 1) < 0.05, `${turned.toFixed(2)} degrees`);
    for (let i = 0; i < 3; i++) await page.keyboard.press('Control+z');
    await drawn();
    step('and Ctrl+Z takes all three back', distance(await centreOf(), before) < 1e-6
        && Math.abs((await field('box3d-yaw')) - yawKey) < 1e-6);

    const gridBefore = await page.locator('#grid-btn.active').count();
    await page.keyboard.press('g');
    step('G toggles the floor grid', await page.locator('#grid-btn.active').count() !== gridBefore);
    await page.keyboard.press('g');
});

await session('a scene nobody touches', async () => {
    await boxedCrate();
    await page.evaluate(async () => (await import('/dev/js/editor.js')).editor.select(null));
    await settle();
    const draws = () => page.evaluate(() => window.draws);
    const before = await draws();
    await nothingFor(1000);
    const idle = await draws() - before;
    step('a 3D scene nobody touches is not drawn again', idle === 0, `${idle} draws in a second`);
    await page.evaluate(async () => {
        const { editor } = await import('/dev/js/editor.js');
        editor.select(editor.annotations[0]);
    });
    step('it is drawn when its box is selected', await eventually(draws, (now) => now > before) > before);
});

await finish();
