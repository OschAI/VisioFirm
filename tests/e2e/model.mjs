/**
 * W9 model loop in a real browser: prediction runs, evaluation against the
 * Final set (two runs side by side, sortable per-image FP/FN, confusion
 * matrices), the editor's prediction-run picker, reveal-on-demand, the
 * "label next by uncertainty" queue order and Compare's Model run picker.
 *
 * Uses the seeded server (tests/e2e/serve.py): signs in as pwuser and mate.
 * Each run creates its own organisation and projects, so it can be re-run
 * against a live server. VF_SHOTS names a folder for screenshots.
 */
import AxeBuilder from '@axe-core/playwright';
import { eventually, launch, settled, visit } from './waits.mjs';

const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const SHOTS = process.env.VF_SHOTS;
const RUN = Date.now().toString(36);
const ORG = `Model Lab ${RUN}`;
const PROJECT = `ModelRuns${RUN}`;

let passed = 0;
let failed = 0;
const problems = [];
const expected = new Set();

function step(name, ok, detail = '') {
    console.log(`${ok ? '  PASS ' : '  FAIL '} ${name.padEnd(66)} ${detail}`);
    ok ? passed++ : failed++;
}

const browser = await launch();

async function login(username) {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
    page.on('console', (m) => {
        if (m.type() === 'error' && !/status of (400|404|409|412|422|503)/.test(m.text())) {
            problems.push(`${username} console: ${m.text()}`);
        }
    });
    page.on('pageerror', (e) => problems.push(`${username} page error: ${e.message}`));
    page.on('response', (r) => {
        if (r.status() >= 400 && !expected.has(r.url())) {
            problems.push(`${username} ${r.status()} ${r.url().replace(BASE, '')}`);
        }
    });
    await page.goto(`${BASE}/auth/login`);
    await page.fill('input[name="identifier"]', username);
    await page.fill('input[name="password"]', 'pw-secret');
    await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);
    return page;
}

const call = (page, method, path, json) => page.evaluate(async ([m, p, body]) => {
    const r = await fetch(`/api/v1${p}`, {
        method: m,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await r.text();
    let parsed = null;
    try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
    return { status: r.status, body: parsed };
}, [method, path, json]);

const page = await login('pwuser');

async function snap(name, target) {
    if (!SHOTS) return;
    await settled(page);
    if (target) await target.screenshot({ path: `${SHOTS}/${name}.png` });
    else await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

async function axe(name, include) {
    await page.evaluate(() => Promise.all(document.getAnimations()
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => null))));
    let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
    if (include) builder = builder.include(include);
    const { violations } = await builder.analyze();
    const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
    step(`axe: ${name}`, bad.length === 0,
        bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`).join('; ').slice(0, 600));
}

async function pickKit(selectId, optionText, scope = '') {
    const root = scope ? `${scope} ` : '';
    await page.locator(`${root}.vf-sel:has(#${selectId}) .vf-sel__btn`).click();
    await page.locator('.vf-sel__pop:popover-open [role="option"]').filter({ hasText: optionText }).first().click();
}

const box = (label, x, y = 20, w = 80, h = 80) => ({ label, bbox: [x, y, w, h] });

try {
    // ------------------------------------------------------------ setup
    const org = (await call(page, 'POST', '/orgs', { name: ORG })).body.slug;
    await call(page, 'PUT', `/orgs/${org}/members`, { username: 'mate', role: 'editor' });
    const created = await call(page, 'POST', '/projects', {
        name: PROJECT, setup_type: 'Bounding Box', classes: ['car', 'person'], org,
    });
    step('project created in a shared organisation', created.status === 201, created.body?.detail ?? '');
    const folder = created.body.name;

    const uploaded = await page.evaluate(async (project) => {
        const form = new FormData();
        for (let i = 0; i < 3; i++) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
            const g = canvas.getContext('2d');
            g.fillStyle = `hsl(${i * 70} 30% 82%)`;
            g.fillRect(0, 0, 640, 480);
            g.fillStyle = i === 0 ? '#c33' : '#36c';
            g.fillRect(60 + i * 30, 60, 200, 200);
            form.append('files', await new Promise((done) => canvas.toBlob(done, 'image/png')), `i${i}.png`);
        }
        const r = await fetch(`/api/v1/projects/${encodeURIComponent(project)}/images`, { method: 'POST', body: form });
        return r.status;
    }, folder);
    step('three images uploaded', uploaded === 200 || uploaded === 201, String(uploaded));

    // Final annotations (drafts, so images stay in the queue).
    await call(page, 'PUT', `/projects/${folder}/images/i0.png/annotations`, {
        annotations: [box('car', 10, 10, 100, 100), box('person', 200, 10, 100, 100)],
        mark_reviewed: false,
    });
    await call(page, 'PUT', `/projects/${folder}/images/i1.png/annotations`, {
        annotations: [box('car', 10, 10, 100, 100)],
        mark_reviewed: false,
    });
    // Run 1 (model yolo11n): 3 predictions on i0, 1 on i1.
    await call(page, 'PUT', `/projects/${folder}/images/i0.png/predictions`, {
        origin: 'model:yolo11n',
        predictions: [
            { ...box('car', 10, 10, 100, 100), confidence: 0.9 },
            { ...box('person', 200, 10, 100, 100), confidence: 0.8 },
            { ...box('person', 400, 360, 60, 60), confidence: 0.5 },
        ],
    });
    const runs1 = (await call(page, 'GET', `/projects/${folder}/runs`)).body;
    const run1 = runs1[0];
    await call(page, 'PUT', `/projects/${folder}/images/i1.png/predictions`, {
        origin: 'model:yolo11n',
        run_id: run1.id,
        predictions: [{ ...box('person', 10, 10, 100, 100), confidence: 0.7 }],
    });
    // Run 2 (model yolov8s): one car prediction on i0, kept beside run 1.
    await call(page, 'PUT', `/projects/${folder}/images/i0.png/predictions`, {
        origin: 'model:yolov8s',
        replace: false,
        predictions: [{ ...box('car', 10, 10, 100, 100), confidence: 0.85 }],
    });
    const runs = (await call(page, 'GET', `/projects/${folder}/runs`)).body;
    step('two prediction runs are recorded with counts',
        runs.length === 2 && runs.some((r) => r.id === run1.id && r.prediction_count === 4 && r.image_count === 2),
        runs.map((r) => `${r.model}:${r.prediction_count}`).join(' '));

    // ------------------------------------------------- evaluation page
    await visit(page, `${BASE}/projects/${folder}/runs`);
    await eventually(() => page.locator('#runs-table-body tr').count(), (n) => n === 2);
    step('the runs page lists both runs', (await page.locator('#runs-table-body tr').count()) === 2,
        await page.locator('#runs-table-body').innerText());
    await snap('model-runs-page');

    // Keyboard path: the stepper changes with the arrow keys.
    await page.locator('#runs-iou').focus();
    await page.keyboard.press('ArrowUp');
    await settled(page);
    step('the IoU stepper works from the keyboard',
        (await page.locator('#runs-iou').inputValue()) === '0.55',
        await page.locator('#runs-iou').inputValue());
    await page.keyboard.press('ArrowDown');
    await settled(page);
    // Keyboard-only: pick a run through the kit select.
    await page.locator('.vf-sel:has(#runs-run) .vf-sel__btn').focus();
    await page.keyboard.press('Enter');
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await settled(page);
    const pickedByKeyboard = await page.locator('.vf-sel:has(#runs-run) .vf-sel__value').innerText();
    step('the run picker works from the keyboard', pickedByKeyboard.includes('yolo11n'), pickedByKeyboard);

    await pickKit('runs-run', 'yolo11n');
    await pickKit('runs-baseline', 'yolov8s');
    await page.locator('#runs-evaluate').click();
    await eventually(() => page.locator('#evaluation-results .eval-task').count(), (n) => n >= 1);
    step('evaluating two runs shows results and a baseline', await page.locator('#evaluation-results .eval-task').count() === 1
        && await page.locator('.eval-confusion').count() === 2
        && await page.locator('.eval-classes tbody tr').count() === 2);
    const summaryText = await page.locator('.eval-summary').innerText();
    step('the summary has precision, recall, F1, mAP and the baseline columns',
        ['Precision', 'Recall', 'F1', 'mAP@.5', 'mAP@.5:.95', 'Baseline', 'Delta'].every((label) => summaryText.includes(label))
        && summaryText.includes('0.750'), summaryText.replace(/\s+/g, ' ').slice(0, 160));
    const unseen = await page.locator('.eval-unseen').allInnerTexts();
    step('and says which run has nothing on some of the images', unseen.length === 1
        && unseen[0].startsWith('1 of these images has no suggestion from the baseline run.'), unseen.join(' | '));
    const headText = await page.locator('.eval-classes thead').innerText();
    step('per-class metrics include AP and the baseline side by side',
        headText.includes('Base P') && headText.includes('Base AP'), headText.replace(/\s+/g, ' '));
    const matrixText = await page.locator('.eval-confusion').first().innerText();
    step('the confusion matrix has classes and a background', matrixText.includes('background') && matrixText.includes('person'),
        matrixText.replace(/\s+/g, ' ').slice(0, 100));

    // Sortable per-image FP/FN columns.
    const firstRow = () => page.locator('.eval-items tbody tr').first().getAttribute('data-item');
    const fnSort = page.locator('.eval-items button[data-col="fn"]');
    await fnSort.click();
    await settled(page);
    const desc = await page.locator('.eval-items th[aria-sort="descending"]').innerText();
    const descFirst = await firstRow();
    await fnSort.click();
    await settled(page);
    const asc = await page.locator('.eval-items th[aria-sort="ascending"]').innerText();
    const ascFirst = await firstRow();
    step('per-image FP/FN columns sort both ways',
        asc.toLowerCase().includes('fn') && desc.toLowerCase().includes('fn') && ascFirst !== descFirst,
        `${descFirst} -> ${ascFirst}`);

    await snap('model-runs-evaluation');
    await axe('the evaluation page', '#runs-page');

    // Saved evaluation opens again.
    await eventually(() => page.locator('#evaluations-table-body tr').count(), (n) => n >= 1);
    step('the evaluation is saved and listed', await page.locator('#evaluations-table-body tr').count() === 1);
    await page.locator('#evaluations-table-body .eval-open').first().click();
    await settled(page);
    step('a saved evaluation opens', await page.locator('#results-card').isVisible());
    step('one that is measured as evaluations are now has no warning', await page.locator('.eval-outdated').count() === 0);

    // One that an earlier version measured: the answers are changed on their way, there is no such version here.
    const older = (evaluation) => ({ ...evaluation, outdated: true, repeatable: true });
    await page.route('**/evaluations**', async (route) => {
        const response = await route.fetch();
        const body = await response.json();
        await route.fulfill({ response, json: Array.isArray(body) ? body.map(older) : older(body) });
    });
    await page.reload();
    await settled(page);
    step('the list says which evaluations were measured in an earlier way',
        await page.locator('#evaluations-table-body .eval-badge--outdated').count() === 1);
    await page.locator('#evaluations-table-body .eval-open').first().click();
    await page.locator('.eval-outdated').waitFor();
    step('an evaluation measured in an earlier way says not to compare it',
        (await page.locator('.eval-outdated').innerText()).includes('do not compare'));
    await snap('model-evaluation-outdated');
    await axe('an evaluation measured in an earlier way', '#runs-page');
    await page.unroute('**/evaluations**');
    await page.locator('#evaluate-again').click();
    await eventually(() => page.locator('#evaluations-table-body tr').count(), (n) => n === 2);
    const [again, before] = (await call(page, 'GET', `/projects/${folder}/evaluations`)).body;
    step('it is measured again as it was asked for then',
        again.run_id === before.run_id && again.baseline_run_id === before.baseline_run_id
        && JSON.stringify(again.parameters) === JSON.stringify(before.parameters), JSON.stringify(again.parameters));
    step('the new one has no warning', await page.locator('.eval-outdated').count() === 0);

    // -------------------------------------------- prediction filter run picker
    await visit(page, `${BASE}/annotation/${folder}`);
    await page.locator('#image-grid .vb-cell[data-tip="i0.png"]').click();
    await eventually(() => page.locator('#annotation-summary').innerText(), (t) => t === '4 of 4 suggestions');
    await page.click('#prediction-filter-toggle');
    // Until their names are here, the runs go by their ids.
    await page.locator('#pf-runs-state', { hasText: 'Loading' }).waitFor({ state: 'detached' });
    step('the prediction filter lists runs on this image',
        await page.locator('#pf-runs-section').isVisible()
        && await page.locator('#pf-run option').count() === 3);
    await pickKit('pf-run', 'yolo11n', '#prediction-filter-panel');
    step('picking a run filters the predictions to it',
        (await page.locator('#annotation-summary').innerText()) === '3 of 4 suggestions',
        await page.locator('#annotation-summary').innerText());
    await pickKit('pf-run', 'yolov8s', '#prediction-filter-panel');
    step('picking the other run shows its one prediction',
        (await page.locator('#annotation-summary').innerText()) === '1 of 4 suggestions',
        await page.locator('#annotation-summary').innerText());
    await pickKit('pf-run', 'All runs', '#prediction-filter-panel');
    await snap('model-prediction-filter');
    await axe('the editor prediction filter', '#prediction-filter');
    await page.click('#prediction-filter-toggle');

    // ---------------------------------------------- reveal on demand setting
    await visit(page, `${BASE}/projects/${folder}/settings`);
    await pickKit('preannotation-reveal', 'On first draw or request');
    await page.locator('#preannotation-form button[type="submit"]').click();
    await page.locator('#preannotation-feedback', { hasText: 'Saved' }).waitFor();
    const configured = await call(page, 'GET', `/projects/${folder}/settings`);
    step('reveal on demand is saved in project settings',
        configured.body.preannotation.reveal === 'on_demand', JSON.stringify(configured.body.preannotation));
    await snap('model-settings-reveal', page.locator('#preannotation'));

    // -------------------------------------------- reveal on demand in the editor
    await visit(page, `${BASE}/annotation/${folder}`);
    await page.locator('#image-grid .vb-cell[data-tip="i0.png"]').click();
    await eventually(() => page.locator('#annotation-summary').innerText(), (t) => t === '4 hidden');
    step('predictions start hidden with reveal on demand',
        (await page.locator('#annotation-summary').innerText()) === '4 hidden'
        && await page.locator('#reveal-predictions-btn').isVisible());
    await page.locator('#reveal-predictions-btn').click();
    await eventually(() => page.locator('#annotation-summary').innerText(), (t) => t === '4 of 4 suggestions');
    step('Reveal predictions shows them and hides the button',
        await page.locator('#reveal-predictions-btn').isHidden(),
        await page.locator('#annotation-summary').innerText());

    // On another image they start hidden again; drawing a first region reveals them.
    await visit(page, `${BASE}/annotation/${folder}`);
    await page.locator('#image-grid .vb-cell[data-tip="i1.png"]').click();
    await eventually(() => page.locator('#annotation-summary').innerText(), (t) => t === '1 hidden');
    const canvas = await page.locator('#labeling-canvas').boundingBox();
    await page.mouse.move(canvas.x + canvas.width * 0.3, canvas.y + canvas.height * 0.35);
    await page.mouse.down();
    await page.mouse.move(canvas.x + canvas.width * 0.5, canvas.y + canvas.height * 0.6, { steps: 8 });
    await page.mouse.up();
    await eventually(() => page.locator('#annotation-summary').innerText(), (t) => t === '1 of 1 suggestion');
    step('drawing a first region reveals the image\'s predictions',
        (await page.locator('#annotation-summary').innerText()) === '1 of 1 suggestion'
        && await page.locator('#reveal-predictions-btn').isHidden(),
        await page.locator('#annotation-summary').innerText());

    // ------------------------------------------------ label next by uncertainty
    await visit(page, `${BASE}/annotation/${folder}`);
    await page.locator('#image-grid .vb-cell[data-tip="i0.png"]').click();
    await page.waitForSelector('#queue-order');
    await pickKit('queue-order', 'Least confident');
    await settled(page);
    step('the queue order picker marks the queue as uncertainty-ordered',
        (await page.locator('#task-chips').innerText()).includes('Next: least confident'),
        await page.locator('#task-chips').innerText());
    await page.locator('#next-task-btn').click();
    const claimed = await eventually(() => page.locator('.image-info-text').innerText(), (t) => t.includes('i2.png'));
    step('Next task takes the least-confident image (no predictions first)', claimed.includes('i2.png'), claimed);
    await snap('model-queue-order');

    // ------------------------------------------------- Compare Model run picker
    const mine = await call(page, 'POST', `/projects/${folder}/images/i0.png/sets`, { start: 'blank' });
    await call(page, 'PUT', `/projects/${folder}/sets/${mine.body.id}/annotations`, {
        annotations: [box('car', 10, 10, 100, 100)], submit: true,
    });
    await visit(page, `${BASE}/annotation/${folder}`);
    await page.locator('#image-grid .vb-cell[data-tip="i0.png"]').click();
    await page.waitForSelector('#annotation-tabs .ma-tab');
    await settled(page);
    await page.locator('#annotation-tabs .ma-tab', { hasText: 'Compare' }).click();
    await page.waitForSelector('#compare-panel:not([hidden]) .ma-compare__bar');
    await settled(page);
    step('Compare has a Model run picker', await page.locator('#compare-panel .ma-model').isVisible()
        && await page.locator('#compare-run option').count() === 3);
    await pickKit('compare-run', 'yolo11n', '#compare-panel');
    await eventually(() => page.locator('#compare-panel .ma-compare__table thead').innerText(),
        (t) => t.toLowerCase().includes('model · yolo11n'));
    step('Compare picks the selected prediction run as the Model column',
        (await page.locator('#compare-panel .ma-compare__table thead').innerText()).toLowerCase().includes('model · yolo11n'),
        (await page.locator('#compare-panel .ma-compare__table thead').innerText()).replace(/\s+/g, ' '));
    await snap('model-compare-run', page.locator('#compare-panel'));
    await axe('Compare with the Model run picker', '#compare-panel');

    // ------------------------------- a run is still evaluated once its images are approved
    await visit(page, `${BASE}/annotation/${folder}`);
    await page.locator('#image-grid .vb-cell[data-tip="i1.png"]').click();
    await page.locator('#reveal-predictions-btn').click();
    await page.locator('#approve-btn').click();
    const approved = await eventually(async () => (await call(page, 'GET', `/projects/${folder}/images/i1.png/annotations`)).body,
        (body) => body.predictions.length === 0);
    step('approving an image clears its predictions from the editor', approved.predictions.length === 0,
        `${approved.predictions.length} left`);
    await visit(page, `${BASE}/projects/${folder}/runs`);
    await eventually(() => page.locator('#runs-table-body tr').count(), (n) => n === 2);
    await pickKit('runs-run', 'yolo11n');
    await page.locator('#runs-evaluate').click();
    await page.locator('#evaluation-results .eval-items tbody tr', { hasText: 'i1.png' }).waitFor();
    const approvedRow = await page.locator('.eval-items tbody tr', { hasText: 'i1.png' }).locator('td').allInnerTexts();
    step('the run is still measured on the approved image', Number(approvedRow[2]) === 1, approvedRow.join(' '));
} catch (error) {
    step('ran without throwing', false, error.message.split('\n')[0]);
}

console.log('\n--- problems ---\n' + (problems.join('\n') || '  none'));
console.log(`\nRESULT: ${passed}/${passed + failed} steps passed, ${problems.length} problems`);
await browser.close();
process.exit(failed || problems.length ? 1 : 0);
