/**
 * Every action that the palette offers, run in every kind of project, with
 * nothing in hand and with an object selected: none throws, and none is
 * offered that does nothing.
 *
 * Expects `tests/e2e/serve.py` running with its video, Yard3D and Room3D projects.
 */
import { createHash } from 'node:crypto';
import { SHAPES, drag, expected, fresh, leavingEdits, openImage, owner, project, task, write } from './edges-lib.mjs';
import { call, finish, openEditor, openVideo, press, problems, step } from './keyboard-lib.mjs';
import { eventually, settled } from './waits.mjs';

/** Everything an action can change that a person sees or the save sends. */
const shownState = async (page, id) => {
    // Where the camera of a 3D view stands shows in the picture alone, which software WebGL on a busy machine takes long to draw.
    const scene = page.locator('.view3d-stage > canvas').first();
    const picture = id.startsWith('view.zoom') && await scene.isVisible() ? createHash('md5').update(await scene.screenshot({ timeout: 120_000 })).digest('hex') : '';
    return picture + await page.evaluate(async () => {
        const isVideo = document.getElementById('video-canvas') !== null;
        const g = isVideo ? (await import('/dev/js/video.js')).editor : (await import('/dev/js/editor.js')).editor;
        const view = { ...g.viewport };
        const dom = [...document.body.querySelectorAll('*')].map((element) => [
            element.className?.baseVal ?? element.className, element.getAttribute('aria-pressed'), element.getAttribute('aria-expanded'),
            element.hidden, element.matches(':popover-open, dialog:modal'), element.tagName === 'INPUT' ? element.value : '',
        ].join('~')).join('|');
        return JSON.stringify([g.annotations, view, g.tool, g.index, g.range, g.timelineZoom,
                               g.gridShown, isVideo ? g.video.paused : null, document.activeElement?.id, dom,
                               document.getElementById('pane-text')?.textContent]);
    });
};

/** What may rightly change nothing to see: a copy, a turn that waits for the mouse, a view, a tool, a pane, a range or a save that is as asked already. */
const QUIET = new Set(['edit.copy', 'edit.paste', 'object.rotate', 'view.reset', 'video.fit', 'tool.select', 'panel.object',
    'range.end', 'video.save', 'image.save']);

async function runAll(kind, open, selects) {
    const page = owner;
    await open();
    const offered = await page.evaluate(async () => {
        const { editorActions } = await import('/dev/js/ui/keyboard/actions.js');
        return editorActions().filter((action) => !action.gesture).map((action) => action.id);
    });
    const thrown = [];
    /** The actions offered, and whether one changed anything in any of its runs. */
    const acted = new Map();
    const onError = (error) => thrown.push(error.message);
    page.on('pageerror', onError);
    const start = problems.length;
    for (const id of offered) {
        // Both with nothing in hand and with an object selected.
        for (const selected of selects ? [false, true] : [false]) {
            const ready = await page.evaluate(async ([action, pick]) => {
                const isVideo = document.getElementById('video-canvas') !== null;
                const { editorActions, isAvailable } = await import('/dev/js/ui/keyboard/actions.js');
                if (isVideo) {
                    const { editor: v } = await import('/dev/js/video.js');
                    v.select(pick ? v.annotations[0] ?? null : null);
                } else {
                    const { editor: g } = await import('/dev/js/editor.js');
                    const suited = (a) => !action.startsWith('suggestion.') || a.isPreannotation;
                    g.select(pick ? g.annotations.find(suited) ?? null : null);
                }
                const found = editorActions().find((entry) => entry.id === action);
                return Boolean(found && isAvailable(found));
            }, [id, selected]);
            if (!ready) continue;
            const before = await shownState(page, id);
            const errors = thrown.length;
            await page.evaluate(async (action) => (await import('/dev/js/ui/keyboard/actions.js')).runAction(action), id)
                .catch((error) => thrown.push(`${id}: ${error.message.split('\n')[0]}`));
            await settled(page);
            // What it changes may come from the server: wait for it, unless it may change nothing.
            const changed = async () => await shownState(page, id) !== before;
            const did = await changed() || (!acted.get(id) && !QUIET.has(id) && await eventually(changed));
            acted.set(id, acted.get(id) || did);
            if (thrown.length > errors && !thrown.at(-1).startsWith(id)) thrown.push(`(during ${id})`);
            await page.evaluate(() => {
                document.querySelectorAll('dialog:modal').forEach((dialog) => dialog.close());
                document.querySelectorAll('.modal.is-open :is(.close-btn, [data-close])').forEach((button) => button.click());
                window.dispatchEvent(new Event('blur'));
                document.activeElement?.blur?.();
            });
            if (['image.browse', 'image.approve', 'edit.delete', 'edit.undo', 'image.next'].includes(id)) await open();
        }
    }
    page.off('pageerror', onError);
    // The page errors are this check's to report.
    expected(start, /page error/);
    step(`${kind}: no action throws`, thrown.length === 0, thrown.join('; '));
    const idle = [...acted].filter(([id, did]) => !did && !QUIET.has(id)).map(([id]) => id);
    step(`${kind}: none is offered that does nothing`, idle.length === 0, idle.join(', '));
    await page.evaluate(() => document.querySelector('.shortcuts-sidebar')?.classList.remove('is-open'));
}

/** The kinds of image project, a session's worth of actions at a time. */
const KINDS = {
    'boxes and outlines': ['Bounding Box', 'Oriented Bounding Box', 'Segmentation'],
    'classes, text and keypoints': ['Classification', 'Text Recognition (OCR)', 'keypoints'],
    'lines and points': ['polyline', 'point'],
};

async function everyImageAction(kinds) {
    for (const kind of kinds) {
        const shape = SHAPES[kind];
        const preset = /[A-Z]/.test(kind);
        const name = await project(`Every${kind.replace(/\W/g, '').slice(0, 12)}`, preset
            ? { setup_type: kind, classes: ['car', 'van'] } : { setup_type: 'Multi-task', tasks: [task(kind, ['car', 'van'])] });
        for (const image of ['shot_1.png', 'shot_2.png']) {
            const answer = await write(name, image, [shape, { ...shape, label: 'van' }].slice(0, kind === 'Classification' ? 1 : 2));
            if (answer.detail) throw new Error(`${kind}: ${JSON.stringify(answer)}`);
            // One more, suggested: a person's and a suggestion are there to act on.
            await call(owner, 'PUT', `/projects/${name}/images/${image}/predictions`, { replace: true, predictions: [{ ...shape, confidence: 0.9 }] });
        }
        await runAll(kind, () => openEditor(owner, name), kind !== 'Classification');
    }
}

for (const [some, kinds] of Object.entries(KINDS)) await fresh(`every action, ${some}`, leavingEdits(() => everyImageAction(kinds)));

async function everyMaskAction() {
    const mask = await project('EveryMask', { setup_type: 'Semantic Segmentation', classes: ['car', 'van'] });
    await runAll('Semantic Segmentation', () => openEditor(owner, mask), false);
}

/** Those of a 3D project, with a box `cz` away. */
const every3DAction = (name, cz) => async () => {
    const image = (await call(owner, 'GET', `/projects/${name}/images/page?limit=1`)).items[0].filename;
    const kept = (await call(owner, 'GET', `/projects/${name}/images/${image}/annotations`)).annotations;
    await write(name, image, [{ label: (await call(owner, 'GET', `/projects/${name}`)).classes[0],
                                box3d: { cx: 0, cy: 0.4, cz, length: 1, width: 1, height: 1, yaw: 0, pitch: 0, roll: 0 } }]);
    await runAll(name, () => openImage(owner, name), true);
    await write(name, image, kept);
};

async function everyVideoAction() {
    for (const [name, has] of [['VideoTracks', true], ['VideoPose', false], ['FieldsVideo', false]]) {
        const { id } = (await call(owner, 'GET', `/projects/${name}/videos`))[0];
        await runAll(name, async () => {
            await openVideo(owner, name);
            if (!has) return;
            await press(owner, 'r');
            await drag(owner, '#video-canvas', [-120, -80], [-50, -20]);
        }, has);
        await openVideo(owner, name);
        await call(owner, 'DELETE', `/projects/${name}/annotations?video_id=${id}`);
    }
}

await fresh('every action, label maps', leavingEdits(everyMaskAction));
await fresh('every action, photographs in 3D', leavingEdits(every3DAction('Yard3D', 6)));
await fresh('every action, scenes', leavingEdits(every3DAction('Room3D', 0)));
await fresh('every action, videos', leavingEdits(everyVideoAction));

await finish();
