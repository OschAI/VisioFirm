/**
 * The team workflow, end to end in a real browser: the project's workflow
 * settings, assigning from the image browser, the soft claim another person
 * sees, working through a queue (submit and next, skip with a reason), the
 * reviewer's queue and rejection, and an issue pinned to the image.
 *
 * Expects `tests/e2e/serve.py` running, with accounts `pwuser` and `mate`
 * (password `pw-secret`). Names are unique per run, so it can be re-run
 * against a live server. Any console error, page error or failed request
 * fails the run. With VF_SHOTS set, screenshots are saved in that folder.
 */
import { mkdirSync } from 'node:fs';
import { eventually, launch, settled } from './waits.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
const RUN = Date.now().toString(36);
const PROJECT = `Flow${RUN}`;
const IMAGES = ['a.png', 'b.png', 'c.png', 'd.png'];

const problems = [];
const steps = [];
function step(name, ok, detail = '') {
    steps.push(ok);
    console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(58)} ${detail}`);
}

if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const shot = (page, name) => SHOTS ? page.screenshot({ path: `${SHOTS}/${name}.png` }) : null;

const browser = await launch();

async function login(username) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    page.on('console', (m) => { if (m.type() === 'error') problems.push(`${username} console: ${m.text()}`); });
    page.on('pageerror', (e) => problems.push(`${username} page error: ${e.message}`));
    page.on('response', (r) => { if (r.status() >= 400) problems.push(`${username} ${r.status()} ${r.url().replace(BASE, '')}`); });
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

/** Call the API from the page, as the signed-in person; returns the JSON body. */
const call = (page, method, path, json) => page.evaluate(async ([m, p, body]) => {
    const r = await fetch(`/api/v1${p}`, {
        method: m, headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    return r.status === 204 ? null : r.json();
}, [method, path, json]);

const shown = (page) => page.evaluate(() => document.querySelector('.image-info-text').textContent.split(' ')[0]);
const chips = (page) => page.locator('#task-chips .wf-chip').allTextContents();

/** Draw a box on the image in view. */
async function drawBox(page) {
    const canvas = await page.locator('#labeling-canvas').boundingBox();
    await page.mouse.move(canvas.x + canvas.width * 0.35, canvas.y + canvas.height * 0.35);
    await page.mouse.down();
    await page.mouse.move(canvas.x + canvas.width * 0.5, canvas.y + canvas.height * 0.6, { steps: 8 });
    await page.mouse.up();
}

try {
    // ------------------------------------------------------------ the setup
    const owner = await login('pwuser');
    const org = (await call(owner, 'POST', '/orgs', { name: `Flow Lab ${RUN}` })).slug;
    await call(owner, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
    await call(owner, 'POST', '/projects', {
        name: PROJECT, setup_type: 'Bounding Box', classes: ['circle', 'square'], upload_id: null, target_fps: 5, org,
    });
    // Images drawn in the page: a project needs no files on disk.
    await owner.evaluate(async ([project, names]) => {
        const form = new FormData();
        for (const [i, name] of names.entries()) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
            const g = canvas.getContext('2d');
            g.fillStyle = ['#e5e7eb', '#dbeafe', '#dcfce7', '#fef3c7'][i];
            g.fillRect(0, 0, 640, 480);
            g.fillStyle = '#c33';
            g.fillRect(100 + 40 * i, 120, 160, 160);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), name);
        }
        await fetch(`/api/v1/projects/${project}/images`, { method: 'POST', body: form });
    }, [PROJECT, IMAGES]);

    // ------------------------------------------------------ project settings
    await owner.goto(`${BASE}/projects/${PROJECT}/settings#workflow`);
    await owner.locator('#workflow-form [data-field="review"] [data-value="all"]').click();
    await owner.locator('#workflow-form [data-field="skip"] [data-value="others"]').click();
    await owner.locator('#workflow-form .vf-switch:has(input[name="skip_comment"])').click();
    await owner.click('#workflow-form button[type="submit"]');
    await owner.locator('#workflow-feedback', { hasText: 'Saved' }).waitFor();
    if (SHOTS) await owner.locator('#workflow').screenshot({ path: `${SHOTS}/settings-team-workflow.png` });
    const rules = (await call(owner, 'GET', `/projects/${PROJECT}/settings`)).workflow;
    step('the settings card saves the workflow',
        rules.review === 'all' && rules.skip === 'others' && rules.skip_comment === true, JSON.stringify(rules));

    // ------------------------------------------------------------- assigning
    await owner.goto(`${BASE}/annotation/${PROJECT}`);
    await owner.click('#list-toggle-btn');
    await owner.waitForSelector('#image-grid-head');
    await settled(owner);
    const TEAM = ['stage', 'assignees', 'claims', 'issues'];
    const columns = () => owner.locator('#image-grid-head > *').evaluateAll((all) => all.map((one) => one.dataset.col));
    const ticked = await owner.locator('#columns-list input:checked').evaluateAll((all) => all.map((one) => one.dataset.key));
    const empty = await columns();
    step('a shared project has Stage, Assignee, Editing and Issues, shown once they say something',
        TEAM.every((key) => ticked.includes(key) && !empty.includes(key)), empty.join('|'));
    for (const name of IMAGES.slice(0, 3)) {
        await owner.locator('#image-grid .vb-cell', { hasText: name }).locator('.vb-check').check();
    }
    await owner.click('#assign-btn');
    await owner.locator('#assign-people [data-username="mate"]').click();
    await owner.waitForSelector('#assign-people [data-username="mate"][aria-pressed="true"]');
    await settled(owner);  // the chip's colour eases in
    await shot(owner, 'grid-assign-popover');
    await owner.click('#assign-form button[type="submit"]');
    await owner.locator('#image-grid .vb-cell', { hasText: 'a.png' }).locator('.wf-person', { hasText: 'Mate' }).waitFor();
    step('the first assignment brings the Assignee column', (await columns()).includes('assignees'), (await columns()).join('|'));
    const assigned = await call(owner, 'GET', `/projects/${PROJECT}/images?limit=10`);
    step('Assign gives the selected images to mate',
        assigned.filter((i) => i.assignees.some((a) => a.name === 'Mate Tester')).length === 3);

    /** A popover of the bottom bar is in front all over, and a click inside leaves it open. */
    const inFront = async (p, panel) => {
        await p.locator(panel).waitFor();
        const covered = await p.evaluate((selector) => {
            const form = document.querySelector(selector);
            const box = form.getBoundingClientRect();
            const points = [[4, 4], [box.width - 4, 4], [4, box.height - 4], [box.width - 4, box.height - 4], [box.width / 2, box.height / 2]];
            return points.map(([x, y]) => document.elementFromPoint(box.left + x, box.top + y))
                .filter((el) => !form.contains(el)).map((el) => el?.id || el?.className || 'outside the window');
        }, panel);
        const box = await p.locator(panel).boundingBox();
        await p.mouse.click(box.x + 5, box.y + 5);
        const open = await p.locator(panel).isVisible();
        return [covered.length === 0 && open, [...covered, open ? '' : 'a click closed it'].filter(Boolean).join(', ')];
    };

    // ------------------------------------------------------- the soft claim
    const mate = await login('mate');
    await mate.goto(`${BASE}/annotation/${PROJECT}`);
    await mate.locator('#status-filter [data-queue="annotate"] [data-queue-count]', { hasText: '3' }).waitFor();
    step('My queue counts the assigned images only', true);
    await mate.click('#status-filter [data-queue="annotate"]');
    await mate.locator('#image-grid .vb-cell').first().click();
    await mate.waitForFunction(() => document.querySelector('.image-info-text').textContent.includes('.png'));
    await mate.waitForFunction(() => document.getElementById('approve-btn').textContent === 'Submit & next');
    step('in a queue the button submits and moves on', true);
    const first = await shown(mate);
    step('the queue starts with an image assigned to mate', first === 'a.png', first);

    await owner.click('#grid-toggle-btn');
    await owner.locator('#image-grid .vb-cell', { hasText: 'a.png' }).click();
    await owner.locator('#task-chips .wf-chip--editing', { hasText: 'Mate is editing' }).waitFor();
    step('the other person sees who is editing', true, (await chips(owner)).join(' · '));
    await shot(owner, 'editor-claim-chip');

    // ------------------------------------------------------- submit and next
    await drawBox(mate);
    await mate.click('#approve-btn');
    await mate.waitForFunction((before) => !document.querySelector('.image-info-text').textContent.startsWith(before), first);
    const second = await shown(mate);
    step('Submit & next opens the next task', second === 'b.png', second);
    const stage = (await call(mate, 'GET', `/projects/${PROJECT}/images?limit=10`)).find((i) => i.filename === 'a.png').stage;
    step('the submitted image waits for review', stage === 'submitted', stage);

    // ------------------------------------------------------------- skipping
    await mate.setViewportSize({ width: 1280, height: 720 });
    await mate.click('#skip-popover > button');
    step('the Skip panel is in front of the image strip', ...await inFront(mate, '#skip-form'));
    await shot(mate, 'editor-skip-popover');
    await mate.fill('#skip-reason', 'Too blurry to tell');
    await mate.click('#skip-form button[type="submit"]');
    await mate.waitForFunction((before) => !document.querySelector('.image-info-text').textContent.startsWith(before), second);
    step('Skip with a reason moves on', (await shown(mate)) !== 'b.png', await shown(mate));
    const skipNote = await call(mate, 'GET', `/projects/${PROJECT}/images/b.png/comments`);
    step('the reason is posted on the image', skipNote.some((c) => c.body === 'Skipped: Too blurry to tell'));

    // ------------------------------------------------------------- reviewing
    await owner.click('#viewport-btn-annotation');
    await owner.click('#status-filter [data-queue="review"]');
    await owner.waitForFunction(() => {
        const cells = [...document.querySelectorAll('#image-grid .vb-cell:not([hidden])')];
        return cells.length === 1 && !cells[0].classList.contains('is-loading');
    });
    await owner.locator('#image-grid .vb-cell', { hasText: 'a.png' }).click();
    await owner.waitForFunction(() => document.getElementById('approve-btn').textContent === 'Approve & next');
    step('a reviewer in the review queue accepts and moves on', true);
    await owner.locator('#task-chips .wf-chip', { hasText: 'In review' }).waitFor();
    step('opening it puts it in review', true, (await chips(owner)).join(' · '));
    // Earlier notes in the tray would sit over the popover in the screenshot.
    for (const dismiss of await owner.locator('.vf-note__x').all()) await dismiss.click();
    // A list of one image shows one thumbnail, whatever the list before it filled.
    const thumbs = await owner.evaluate(() => [...document.querySelectorAll('.vb-strip .vg-cell')]
        .filter((cell) => cell.getBoundingClientRect().height > 0).length);
    step('the image strip ends where the list does', thumbs === 1, `${thumbs} shown`);
    await owner.setViewportSize({ width: 1280, height: 720 });
    await owner.click('#reject-popover > button');
    step('the Reject panel is in front of the image strip', ...await inFront(owner, '#reject-form'));
    await owner.locator('#reject-categories [data-category="missing_object"]').click();
    await owner.fill('#reject-comment', 'The second square is missing');
    await shot(owner, 'editor-reject-popover');
    await owner.click('#reject-form button[type="submit"]');
    await owner.locator('.vf-note__title', { hasText: 'Your queue is empty' }).waitFor();
    const rejected = (await call(owner, 'GET', `/projects/${PROJECT}/images?limit=10`)).find((i) => i.filename === 'a.png');
    step('Reject sends the image back for rework', rejected.stage === 'rework', rejected.stage);
    const issues = await call(owner, 'GET', `/projects/${PROJECT}/comments?kind=issue`);
    step('the rejection is an issue on the image',
        issues.some((c) => c.image === 'a.png' && c.category === 'missing_object'), String(issues.length));

    // ------------------------------------------------------- a pinned issue
    await mate.goto(`${BASE}/annotation/${PROJECT}`);
    await mate.click('#status-filter [data-queue="annotate"]');
    await mate.locator('#image-grid .vb-cell', { hasText: 'a.png' }).click();
    await mate.locator('#comment-list .wf-issue-tag', { hasText: 'Missing object' }).waitFor();
    step('the annotator sees the issue in the comments', true);
    await mate.click('#comment-kind [data-kind="issue"]');
    await mate.click('#comment-categories [data-category="inaccurate_shape"]');
    await mate.click('#comment-pin');
    const canvas = await mate.locator('#labeling-canvas').boundingBox();
    await mate.mouse.click(canvas.x + canvas.width * 0.6, canvas.y + canvas.height * 0.4);
    await mate.locator('#comment-pin-label', { hasText: 'Pinned at' }).waitFor();
    await mate.fill('#comment-body', 'Left edge is off by a few pixels');
    await mate.click('#comment-send');
    await mate.locator('#comment-list .wf-pin-ref').first().waitFor();
    const pinned = (await call(mate, 'GET', `/projects/${PROJECT}/images/a.png/comments`)).find((c) => c.category === 'inaccurate_shape');
    step('an issue pinned to the image keeps its point', pinned && pinned.x !== null && pinned.kind === 'issue');
    await shot(mate, 'editor-issue-pinned');
    const claimsOnA = async () => (await call(owner, 'GET', `/projects/${PROJECT}/images?limit=10`))
        .find((i) => i.filename === 'a.png').claims.length;
    const heldBefore = await claimsOnA();
    await mate.click('#viewport-btn-annotation');
    const heldAfter = await eventually(claimsOnA, (held) => held === 0);
    step('back in the image browser, the claim is given up', heldBefore === 1 && heldAfter === 0,
        `${heldBefore} -> ${heldAfter}`);

    await owner.click('#viewport-btn-annotation');
    await owner.click('#list-toggle-btn');
    await owner.click('#status-filter [data-status="all"]:not([data-queue])');
    await owner.locator('#image-grid .vb-cell', { hasText: 'a.png' }).locator('[data-col="issues"]', { hasText: '2' }).waitFor();
    step('the Issues column counts the open issues', true);
    await shot(owner, 'grid-list-workflow-columns');
} catch (error) {
    step('ran without throwing', false, error.message.split('\n').slice(0, 4).join(' | '));
}

console.log('\n--- problems ---\n' + (problems.join('\n') || '  none'));
const failed = steps.filter((ok) => !ok).length;
console.log(`\nRESULT: ${steps.length - failed}/${steps.length} steps passed, ${problems.length} problems`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
