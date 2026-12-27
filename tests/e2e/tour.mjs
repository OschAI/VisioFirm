/**
 * The guided tours, the offer of one, and the sample project.
 *
 * Every tour is walked in a laptop's window, a small one and a phone's: a step whose control lost its data-tour
 * name fails here. Then the hands-on steps are done for real. `newcomer` and `latecomer` are this suite's own.
 */
import { BASE, axe, browser, call, chipSays, finish, login, press, session, step, tabTo, watch } from './keyboard-lib.mjs';
import { eventually, settled, visit } from './waits.mjs';

const WINDOWS = [[1280, 720], [1024, 768], [390, 844]];
const shoot = async (page, name) => { if (process.env.VF_SHOTS) await page.screenshot({ path: `${process.env.VF_SHOTS}/${name.replace(/\W+/g, '-')}.png` }); };

/** The step on screen: its words, its control, and whether the light is on the control and the bubble in the window. */
const now = (page) => page.evaluate(() => {
    const bubble = document.querySelector('.driver-popover');
    const target = document.querySelector('.driver-active-element');
    const dark = document.querySelector('.driver-overlay path');
    if (!bubble || !target || !dark) return null;
    const box = target.getBoundingClientRect();
    const place = bubble.getBoundingClientRect();
    const covered = ([x, y]) => dark.isPointInFill(new DOMPoint(x, y));
    const middle = [Math.min(box.x + box.width / 2, innerWidth - 1), Math.min(box.y + box.height / 2, innerHeight - 1)];
    // Just past the light's own margin, on every side the window has room for.
    const around = [[box.x - 14, middle[1]], [box.right + 14, middle[1]], [middle[0], box.y - 14], [middle[0], box.bottom + 14]]
        .filter(([x, y]) => x > 0 && y > 0 && x < innerWidth && y < innerHeight);
    const free = target.matches('#video-canvas, [data-tour="scene"]') ? 24 : 0; // a strip above and below, empty or not needed: the bubble may lie there
    return {
        title: bubble.querySelector('.driver-popover-title').textContent,
        count: bubble.querySelector('.driver-popover-progress-text').textContent,
        target: target.dataset.tour,
        lit: !covered(middle) && around.every(covered),
        inside: place.x >= 0 && place.y >= 0 && place.right <= innerWidth + 0.5 && place.bottom <= innerHeight + 0.5,
        over: place.x < box.right && place.right > box.x && place.y < box.bottom - free && place.bottom > box.y + free,
        focused: bubble.contains(document.activeElement),
        last: bubble.querySelector('.driver-popover-done-btn') !== null,
        wider: document.body.scrollWidth - innerWidth, // hidden, but a step there moves the page aside for good
    };
});

/** The step after `before`, once its bubble is there and its control lit: the light moves first. */
const stepAfter = (page, before = null) => eventually(() => now(page), (at) => at?.lit && at.focused && at.title !== before?.title);
const over = (page) => eventually(async () => (await page.locator('.driver-popover, .driver-overlay').count()) === 0);
const next = (page) => page.locator('.driver-popover-next-btn').click();

/** Start a tour from the Tutorial button, which has a menu where the page has several. */
async function start(page, name) {
    await page.locator('#vf-tutorial > button').click();
    const line = page.locator('#vf-tutorial [role="menuitem"]', { hasText: name });
    if (await line.count()) await line.click();
    return stepAfter(page);
}

const open = (page, project) => visit(page, `${BASE}${project ? `/annotation/${project}` : '/dashboard/'}`);

/** Press Next to the end: the steps are those of `wanted`, each lit and counted, and the count never changes. */
async function walk(page, label, name, wanted) {
    const passed = [];
    const wrong = [];
    for (let at = await start(page, name); ; at = await stepAfter(page, at)) {
        if (!at?.lit || !at.focused || !at.inside) {
            wrong.push(`after ${passed.at(-1) ?? 'the start'}: ${JSON.stringify(at)}`);
            break;
        }
        passed.push(at.target);
        if (at.count !== `${passed.length} of ${wanted.length}`) wrong.push(`${at.target} says ${at.count}`);
        if (/canvas|scene/.test(at.target) && at.over) wrong.push(`the bubble lies on ${at.target}`);
        if (at.wider > 0) wrong.push(`the page is ${at.wider} px wider than the window at ${at.target}`);
        await shoot(page, `${label}-${passed.length}`);
        await next(page);
        if (at.last) break;
    }
    if (passed.join() !== wanted.join()) wrong.push(`${passed.join()} instead of ${wanted.join()}`);
    step(`${label}: every step lights its control`, !wrong.length && await over(page), wrong.join('; '));
}

async function drag(page, from, to) {
    await page.mouse.move(...from);
    await page.mouse.down();
    await page.mouse.move(...to, { steps: 6 });
    await page.mouse.up();
}

const offer = (page) => page.locator('.vf-note', { hasText: 'New here?' });

/** A point of `selector`'s element, by shares of its width and height. */
async function within(page, selector, across, down) {
    const box = await page.locator(selector).boundingBox();
    return [box.x + box.width * across, box.y + box.height * down];
}

const sampleOf = async (page) => (await call(page, 'POST', '/projects/sample', {})).project;

await session('a new account', async () => {
    const page = await login('newcomer');
    const empty = page.locator('.vf-empty__actions');
    await shoot(page, 'empty dashboard');
    step('the empty dashboard offers the tour, a sample and a new project',
        (await empty.locator('button, a').allInnerTexts()).map((t) => t.trim()).join(', ') === 'Take the tour, Try a sample project, New project');
    step('no tour opens by itself, and no card beside the choices', await page.locator('.driver-popover').count() === 0 && await offer(page).count() === 0);
    await axe(page, 'the empty dashboard', 'main');
    await empty.getByText('Take the tour').click();
    let at = await stepAfter(page);
    step('a control the page does not have is not counted', at?.count === '1 of 4', JSON.stringify(at));
    await axe(page, 'a bubble and the page behind it', 'body');
    while (at && !at.last) {
        await next(page);
        at = await stepAfter(page, at);
    }
    await page.locator('.driver-popover').getByText('Try a sample project').click();
    await page.waitForURL(/\/annotation\/Sample_project/);
    const project = page.url().split('/').pop();
    await page.locator('#image-grid .vb-cell').first().waitFor();
    step('the last step leads to the sample project', true);
    step('who took the tour is not offered it again', await offer(page).count() === 0
        && (await call(page, 'GET', '/me/preferences')).offer_tour === false);
    step('asked for again, the sample is the same project', await sampleOf(page) === project);
    await open(page);
    step('the dashboard has it, once', await page.locator('.project-card').count() === 1);
});

await session('the offer, then a picture', async () => {
    const page = await login('latecomer');
    await page.locator('[data-sample]').click();
    await page.waitForURL(/\/annotation\/Sample_project/);
    const card = offer(page);
    await card.waitFor();
    step('a card offers the tour', await page.locator('.driver-popover').count() === 0);
    await axe(page, 'the offer', '.vf-tray');
    await shoot(page, 'offer');
    await eventually(async () => (await call(page, 'GET', '/me/preferences')).offer_tour === false);

    await card.getByText('Take the tour').click();
    let at = await stepAfter(page);
    step('it starts the editor\'s tour, in the editor', at?.target === 'draw-tool', JSON.stringify(at));
    await page.locator('#rect-mode').click();
    at = await stepAfter(page, at);
    step('taking the tool goes on', at?.target === 'classes', JSON.stringify(at));
    await page.locator('.class-tag[data-class="lighthouse"] .class-tag-label').click();
    at = await stepAfter(page, at);
    step('picking a class goes on', at?.target === 'box-canvas', JSON.stringify(at));
    const names = () => page.evaluate(async () => (await import('/dev/js/editor.js')).editor.annotations.map((a) => a.label).sort().join());
    step('and renames none of the suggestions', await names() === 'buoy,sailboat,sailboat', await names());
    // Round the lighthouse, which no suggestion found: its place in the picture, on the canvas.
    const corners = await page.evaluate(async () => {
        const { toCanvasCoords } = (await import('/dev/js/editor.js')).editor;
        const canvas = document.getElementById('labeling-canvas').getBoundingClientRect();
        return [[120, 120], [207, 350]].map(([x, y]) => toCanvasCoords(x, y)).map((p) => [canvas.x + p.x, canvas.y + p.y]);
    });
    await drag(page, ...corners);
    at = await stepAfter(page, at);
    step('drawing the box goes on', at?.target === 'suggestions' && await names() === 'buoy,lighthouse,sailboat,sailboat', JSON.stringify(at));
    await next(page);
    at = await stepAfter(page, at);
    step('Next still works between', at?.target === 'approve', JSON.stringify(at));
    await page.locator('#approve-btn').click();
    step('approving ends the tour', await over(page));
    const project = new URL(page.url()).pathname.split('/').pop();
    const saved = await call(page, 'GET', `/projects/${project}/images/harbour-1.png/annotations`);
    step('the picture is done: the box drawn and the suggestions accepted', saved.reviewed
        && saved.annotations.length === 4 && saved.predictions.length === 0, JSON.stringify(saved).slice(0, 200));

    await page.reload();
    await settled(page);
    step('the offer is made once', await card.count() === 0);
    await page.locator('#vf-tutorial > button').click();
    step('the menu ticks the tour that was seen', await page.locator('#vf-tutorial .fa-check').count() === 1
        && await page.locator('#vf-tutorial .fa-play').count() === 1);
    await axe(page, 'the Tutorial menu', '#vf-tutorial');
});

await session('every step finds its control', async () => {
    const page = await login('pwuser');
    await page.emulateMedia({ reducedMotion: 'reduce' }); // the other sessions see it move
    const sample = await sampleOf(page);
    const image = (canvas, ...more) => ['draw-tool', 'classes', canvas, ...more, 'suggestions', 'approve'];
    const review = ['status', 'picture', 'accept-suggestions', 'analytics', 'export'];
    // The controls each kind of project has: a name lost on one of them fails, whatever the others have.
    const tours = {
        dashboard: ['', { '': ['new-project', 'project', 'workspace', 'menu', 'tutorial'] }],
        image: ['Annotate a picture', {
            [sample]: image('box-canvas'), Streets: image('other-canvas'), PresetSeg: image('other-canvas'),
            PoseGallery: image('other-canvas'), Yard3D: image('box-canvas', 'view-switch'),
        }],
        review: ['Review and export', { [sample]: review, Room3D: review }],
        video: ['', {
            VideoDemo: ['timeline', 'draw-tool', 'classes', 'box-canvas', 'track', 'save', 'export'],
            VideoPose: ['timeline', 'draw-tool', 'classes', 'other-canvas', 'track', 'save', 'export'],
            // It has fields to fill, and nothing to draw.
            FieldsVideo: ['timeline', 'save', 'export'],
        }],
        scene: ['Annotate a 3D scene', { Room3D: ['scene', 'one-click', 'scene', 'box-numbers', 'approve'] }],
    };
    for (const [tour, [name, projects]] of Object.entries(tours)) {
        for (const [project, wanted] of Object.entries(projects)) {
            for (const [width, height] of WINDOWS) {
                await page.setViewportSize({ width, height });
                await open(page, project);
                await walk(page, `${tour} on ${project || 'the dashboard'} at ${width}x${height}`, name, wanted);
            }
        }
    }
});

await session('what a click on a class does', async () => {
    const page = await login('pwuser');
    const state = () => page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        return { labels: g.annotations.map((a) => a.label).join(), selected: g.selected?.label ?? null, next: g.className };
    });
    const pick = (name) => page.locator(`.class-tag[data-class="${name}"] .class-tag-label`).click();
    const [corner] = await call(page, 'GET', '/projects/Corners/images');
    await call(page, 'PUT', `/projects/Corners/images/${corner.filename}/annotations`,
        { annotations: [{ label: 'disc', bbox: [100, 100, 80, 60], task: 'objects' }] });
    for (const task of ['', 'another task']) {
        // A project of its own: the renames below are never saved.
        await open(page, task ? 'Corners' : await sampleOf(page));
        await page.locator('#image-grid .vb-cell').nth(task ? 0 : 3).click();
        await page.locator('#labeling-canvas').waitFor();
        if (task) await press(page, 'Alt+2', 'Alt+1');
        await eventually(async () => (await state()).labels !== '');
        const before = await state();
        step(`nothing is selected on opening a picture${task && ' or changing to another task'}`, before.labels !== '' && before.selected === null, JSON.stringify(before));
        const other = task ? 'block' : 'lighthouse';
        await pick(other);
        const after = await state();
        step('a class picked then is for the next shape, and renames none', after.labels === before.labels && after.next === other, JSON.stringify([before, after]));
    }
    await open(page, await sampleOf(page));
    await page.locator('#image-grid .vb-cell').nth(3).click();
    await eventually(async () => (await state()).labels !== '');
    const [first] = (await state()).labels.split(',');
    const middle = () => page.evaluate(async () => {
        const { toCanvasCoords } = (await import('/dev/js/editor.js')).editor;
        const { x, y, width, height } = (await import('/dev/js/editor.js')).editor.annotations[0];
        const canvas = document.getElementById('labeling-canvas').getBoundingClientRect();
        const at = toCanvasCoords(x + width / 2, y + height / 2);
        return [canvas.x + at.x, canvas.y + at.y];
    });
    await page.locator('#select-mode').click();
    await page.mouse.click(...await middle());
    step('a click selects a shape', (await state()).selected === first, JSON.stringify(await state()));
    const wanted = first === 'buoy' ? 'lighthouse' : 'buoy';
    await pick(wanted);
    step('and a class picked then renames that one', (await state()).labels.split(',')[0] === wanted, JSON.stringify(await state()));
    await page.locator('#rect-mode').click();
    step('the Rectangle tool lets go of it', (await state()).selected === null);
    await press(page, 'Control+z');

    await open(page, 'VideoDemo');
    const video = () => page.evaluate(async () => {
        const { editor } = await import('/dev/js/video.js');
        return { labels: editor.annotations.map((a) => a.label).join(), selected: editor.selected };
    });
    const names = page.locator('.label-list .class-tag-label');
    await names.first().click();
    await drag(page, await within(page, '#video-canvas', 0.4, 0.3), await within(page, '#video-canvas', 0.55, 0.55));
    await page.locator('#save-btn').click();
    await chipSays(page);
    await open(page, 'VideoDemo');
    await eventually(async () => (await video()).labels !== '');
    const frame = await video();
    await names.nth(1).click();
    step('in a video too, nothing is selected and none is renamed', frame.labels !== '' && frame.selected === null
        && JSON.stringify(await video()) === JSON.stringify(frame), JSON.stringify(frame));
});

await session('in a project of your own', async () => {
    const page = await login('pwuser');
    await open(page, 'PlaywrightDemo');
    const note = page.locator('.driver-popover').getByText('This is your own project');
    let at = await start(page, 'Annotate a picture');
    await shoot(page, 'your own project');
    step('the first step says that the work is kept, and offers the sample', await note.count() === 1
        && await page.locator('.vf-tour__sample').count() === 1);
    await axe(page, 'the first step in a project of your own', 'body');
    let urged = '';
    while (at && !at.last) {
        await next(page);
        at = await stepAfter(page, at);
        urged = await page.locator('.vf-tour__try').count() ? await page.locator('.vf-tour__try').innerText() : '';
        if (at?.target === 'box-canvas') step('the step to draw says it too', urged.includes('What you do is kept.'), urged);
    }
    step('Approve is shown, not urged, and cannot be pressed by mistake', at?.target === 'approve' && urged === ''
        && await page.locator('#approve-btn').evaluate((b) => getComputedStyle(b).pointerEvents === 'none'));
    await next(page);
    await open(page, await sampleOf(page));
    await start(page, 'Annotate a picture');
    step('the sample has no such words', await note.count() === 0 && await page.locator('.vf-tour__sample').count() === 0);
});

await session('a video, a scene and a label map by hand', async () => {
    const page = await login('pwuser');
    await open(page, 'VideoDemo');
    let at = await start(page, '');
    await page.mouse.click(...await within(page, '#timeline-canvas', 0.5, 0.1));
    at = await stepAfter(page, at);
    step('video: clicking the timeline goes on', at?.target === 'draw-tool', JSON.stringify(at));
    await page.locator('#rect-mode').click();
    at = await stepAfter(page, at);
    await axe(page, 'a step of the video editor', 'body');
    await page.locator('.label-list .class-tag-label').first().click();
    at = await stepAfter(page, at);
    await drag(page, await within(page, '#video-canvas', 0.4, 0.3), await within(page, '#video-canvas', 0.55, 0.55));
    at = await stepAfter(page, at);
    step('video: drawing a box goes on', at?.target === 'track', JSON.stringify(at));
    await next(page);
    at = await stepAfter(page, at);
    await page.locator('#save-btn').click();
    at = await stepAfter(page, at);
    step('video: saving goes on', at?.target === 'export' && at.last, JSON.stringify(at));

    await open(page, 'Room3D');
    at = await start(page, 'Annotate a 3D scene');
    await page.waitForFunction(() => document.getElementById('view3d-stage').dataset.geometries);
    await axe(page, 'a step of the 3D view', 'body');
    await page.mouse.move(...await within(page, '#view3d-stage', 0.4, 0.5));
    await page.mouse.wheel(0, 60);
    at = await stepAfter(page, at);
    step('scene: moving the view goes on', at?.target === 'one-click', JSON.stringify(at));
    await page.locator('#magic-mode').click();
    at = await stepAfter(page, at);
    step('scene: taking the tool goes on', at?.target === 'scene' && at.title === 'Click an object', JSON.stringify(at));
    await page.mouse.click(...await within(page, '#view3d-stage', 0.46, 0.46));
    at = await stepAfter(page, at);
    step('scene: a click that makes a box goes on', at?.target === 'box-numbers', JSON.stringify(at));
    await next(page);
    at = await stepAfter(page, at);
    step('scene: the last step is Approve', at?.target === 'approve' && at.last, JSON.stringify(at));

    await open(page, 'Streets');
    at = await start(page, 'Annotate a picture');
    await next(page);
    at = await stepAfter(page, at);
    await next(page);
    at = await stepAfter(page, at);
    await drag(page, await within(page, '#labeling-canvas', 0.4, 0.4), await within(page, '#labeling-canvas', 0.5, 0.5));
    at = await stepAfter(page, at);
    step('label map: a stroke goes on', at?.target === 'suggestions', JSON.stringify(at));

    await open(page, await sampleOf(page));
    at = await start(page, 'Review and export');
    await page.locator('#status-filter [data-status="pre_annotated"]').click();
    at = await stepAfter(page, at);
    step('review: choosing what to show goes on', at?.target === 'picture', JSON.stringify(at));
    while (at && !at.last) {
        await next(page);
        at = await stepAfter(page, at);
    }
    await page.locator('[data-tour="export"]').click();
    step('review: Export opens, and the tour is over', await over(page)
        && await eventually(() => page.locator('.is-open, dialog[open]').filter({ hasText: 'Export' }).count()));
});

await session('the keyboard, leaving and starting again', async () => {
    const page = await login('pwuser');
    // Keys pressed while the light still moves are dropped by the library.
    await page.emulateMedia({ reducedMotion: 'reduce' });
    const button = page.locator('#vf-tutorial > button');
    await button.focus();
    await press(page, 'Enter');
    let at = await stepAfter(page);
    step('Enter opens it, with the focus in the bubble', at?.count === '1 of 5', JSON.stringify(at));
    await press(page, 'Enter');
    at = await stepAfter(page, at);
    step('Enter on Next goes on', at?.target === 'project', JSON.stringify(at));
    await press(page, 'ArrowLeft');
    at = await stepAfter(page, at);
    step('the left arrow goes back', at?.target === 'new-project', JSON.stringify(at));
    await press(page, 'Escape');
    step('Esc leaves, and the focus is back on the button', await over(page) && await button.evaluate((b) => b === document.activeElement));
    at = await start(page, '');
    step('the button starts it again from the first step', at?.count === '1 of 5', JSON.stringify(at));
    await page.mouse.click(5, 400);
    step('a click beside the light changes nothing', (await now(page))?.title === at?.title);
    await page.locator('.driver-popover').getByText('Skip').click();
    step('Skip leaves, with the focus back too', await over(page) && await button.evaluate((b) => b === document.activeElement));

    await open(page, await sampleOf(page));
    at = await start(page, 'Annotate a picture');
    step('the picture\'s tour starts at its first step', at?.target === 'draw-tool', JSON.stringify(at));
    step('the control of a hands-on step is reached with Tab', await tabTo(page, '[data-tour="draw-tool"]', 'Tab', 6));
    await press(page, 'Enter');
    at = await stepAfter(page, at);
    step('and used with Enter', at?.target === 'classes', JSON.stringify(at));
    // Out of the bubble, the keys are the editor's again.
    await tabTo(page, '[data-tour="classes"] button', 'Tab', 6);
    await press(page, 'Control+k');
    await page.locator('dialog.vf-palette').waitFor();
    await press(page, 'Escape');
    step('Esc in a dialog closes the dialog, not the tour', await page.locator('dialog.vf-palette[open]').count() === 0
        && (await now(page))?.title === at?.title);
    // The library puts the bubble back above the page once the dialog is gone, which takes the focus out of it.
    await eventually(() => page.evaluate(async () => {
        const button = document.querySelector('.driver-popover-next-btn');
        button.focus();
        for (let frame = 0; frame < 3; frame++) await new Promise(requestAnimationFrame);
        return document.activeElement === button;
    }));
    const state = () => page.evaluate(async () => {
        const { editor: g } = await import('/dev/js/editor.js');
        return JSON.stringify([g.index, g.tool, g.className, g.annotations.length, g.selected]);
    });
    const before = await state();
    await press(page, 'ArrowRight');
    at = await stepAfter(page, at);
    await press(page, 'Delete', '2', 'n');
    step('the bubble\'s keys are not the editor\'s', await state() === before, `${before} ${await state()}`);
    await page.locator('[data-tour="suggestions"]').evaluate((control) => { control.hidden = true; });
    await next(page);
    at = await stepAfter(page, at);
    step('a control hidden before its step is passed over', at?.target === 'approve' && at.last, JSON.stringify(at));
    await page.locator('[data-tour="approve"]').evaluate((control) => { control.style.display = 'none'; });
    step('one that goes during its step ends the tour, being the last', await over(page));
});

await session('a view that comes in slowly', async () => {
    const page = await login('pwuser');
    await open(page, await sampleOf(page));
    // As on a slow machine: once the view comes in, its parts follow one after another, the tool last.
    await page.evaluate(() => {
        const tool = document.querySelector('[data-tour="draw-tool"]');
        tool.style.visibility = 'hidden';
        document.getElementById('annotation-view').addEventListener('transitionrun', () => {
            for (let part = 0; part < 12; part++) {
                const follower = document.body.appendChild(document.createElement('i'));
                follower.style.transition = 'opacity 100ms';
                setTimeout(() => { follower.style.opacity = '0.5'; }, part * 50);
            }
            setTimeout(() => { tool.style.visibility = ''; }, 600);
        }, { once: true });
    });
    const at = await start(page, 'Annotate a picture');
    step('the tour waits for the last of it', at?.target === 'draw-tool', JSON.stringify(at));
    await press(page, 'Escape');
    await over(page);
    // A page that never stands still does not keep the tour from starting.
    await page.locator('#viewport-btn-annotation').click();
    await page.evaluate(() => {
        const restless = document.body.appendChild(document.createElement('i'));
        let on = false;
        setInterval(() => { on = !on; restless.style.opacity = on ? '0.5' : '1'; }, 40);
    });
    step('nor does it wait for ever', await start(page, 'Annotate a picture') !== null);
});

await session('a control moved elsewhere', async () => {
    const page = await login('pwuser');
    // Out of the header and the toolbar, to the foot of the page, in another order and another parent.
    const where = await page.evaluate(() => {
        const foot = document.createElement('footer');
        document.body.append(foot);
        for (const name of ['menu', 'new-project']) foot.append(document.querySelector(`[data-tour="${name}"]`));
        return foot.getBoundingClientRect().y;
    });
    const seen = {};
    for (let at = await start(page, ''); at?.lit; at = await stepAfter(page, at)) {
        seen[at.target] = await page.evaluate(() => {
            const { y, height } = document.querySelector('.driver-active-element').getBoundingClientRect();
            return y + height / 2;
        });
        await next(page);
        if (at.last) break;
    }
    step('the light follows it', seen['new-project'] >= where && seen.menu >= where && Object.keys(seen).length === 5,
        JSON.stringify({ where, ...seen }));
});

await session('less motion, and a reader of a workspace', async () => {
    const calm = await browser.newContext({ reducedMotion: 'reduce', storageState: await (await login('mate')).context().storageState() });
    const page = await calm.newPage();
    watch(page, 'mate');
    const owner = await login('pwuser');
    const { slug } = await call(owner, 'POST', '/orgs', { name: 'Tour Lab' });
    await call(owner, 'PUT', `/orgs/${slug}/members`, { username: 'mate', role: 'viewer' });
    await open(page);
    await call(page, 'PATCH', '/me/preferences', { workspace: slug });
    await open(page);
    step('someone who can only look is offered the tour, not a sample', await page.locator('[data-tour-start]').count() === 1
        && await page.locator('[data-sample], .vf-empty__actions a').count() === 0);
    let at = await start(page, '');
    step('nothing moves for who asked for less motion', await page.evaluate(() => !document.body.classList.contains('driver-fade')));
    while (at && !at.last) {
        await next(page);
        at = await stepAfter(page, at);
    }
    step('nor at the end of the tour', at?.last && await page.locator('.vf-tour__sample').count() === 0, JSON.stringify(at));
    await next(page);
    const { project } = await call(owner, 'POST', '/projects/sample', { org: slug });
    await open(page, project);
    const shown = [];
    for (at = await start(page, 'Annotate a picture'); at; at = await stepAfter(page, at)) {
        shown.push(at.target);
        await next(page);
        if (at.last) break;
    }
    step('nor is told to draw or approve', shown.join() === 'suggestions', shown.join());
    step('and Approve is off', await page.locator('#approve-btn').isDisabled());
});

await finish();
