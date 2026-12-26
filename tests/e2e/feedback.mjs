/**
 * The feedback around saving and jobs: the save chip and the activity tray in
 * the image editor: a save refused, one the network lost and retried, the guard
 * on leaving, an export that leaves the page usable, and a pre-annotation run
 * out of GPU memory resumed on the CPU (the jobs are scripted with page.route:
 * no model runs). Then the video editor's save chip.
 */
import { BASE, PROJECT, axe, chip, expected, makeProject, note, page, run, shot, step } from './feedback-lib.mjs';
import { settled, visit } from './waits.mjs';

await run(async () => {
  await makeProject();
  // The edits here wait for a save that somebody asks for.
  await page.evaluate(() => fetch('/api/v1/me/preferences', {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ autosave: false }) }));
  await visit(page, `${BASE}/annotation/${PROJECT}`);
  await page.waitForSelector('#image-grid .vb-cell:not(.is-loading)');
  await settled(page);
  await axe('the image browser');
  step('editor: no title= tooltips left', await page.locator('#grid-view [title], .canvas-controls [title]').count() === 0);
  await page.locator('#image-grid .vb-cell').first().click();
  await page.waitForFunction(() => document.querySelector('.image-info-text')?.textContent.startsWith('frame'));
  await page.locator('#class-tags-container .class-tag-label').first().click();
  const canvas = await page.locator('#labeling-canvas').boundingBox();
  async function drawBox(at = 0.3) {
    await page.mouse.move(canvas.x + canvas.width * at, canvas.y + canvas.height * at);
    await page.mouse.down();
    await page.mouse.move(canvas.x + canvas.width * (at + 0.2), canvas.y + canvas.height * (at + 0.25), { steps: 8 });
    await page.mouse.up();
  }
  await drawBox();
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('1 unsaved edit'));
  step('chip: counts the edit', true, (await chip.innerText()).trim());
  await shot('editor-dirty', page.locator('.control-panel'));
  await axe('the annotation view');

  // A save the server refuses: it stays failed, says why, and Retry sends it.
  const saveUrl = `${BASE}/api/v1/projects/${PROJECT}/images/frame0.png/annotations`;
  expected.add(saveUrl);
  await page.route(saveUrl, (route) => route.fulfill({
    status: 422, contentType: 'application/json', headers: { 'X-Request-ID': 'c0ffee12aa34bb56' },
    body: JSON.stringify({ detail: 'Annotation 1 is outside the image.', code: 'invalid_request' }),
  }));
  await page.click('#approve-btn');
  const refused = note('Not saved: frame0.png');
  await refused.waitFor();
  step('refused save: the chip says so', (await chip.innerText()).includes('Not saved'));
  step('refused save: the note says why, with the request id',
       (await refused.textContent()).includes('outside the image') && (await refused.textContent()).includes('c0ffee12'));
  await shot('editor-refused', page);
  await page.unroute(saveUrl);
  await chip.click();
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('Saved'));
  step('refused save: the chip retries it, and it goes through', await refused.count() === 0);
  const stored = await page.evaluate(async (p) => (await (await fetch(`/api/v1/projects/${p}/images/frame0.png/annotations`)).json()).annotations.length, PROJECT);
  step('refused save: the server has it now', stored === 1, `annotations=${stored}`);
  await chip.click();
  step('chip: a click shows the image\'s last saves',
       /Approved, 1 object[\s\S]*failed/.test(await page.locator('.vf-save-log').textContent()));
  await shot('editor-save-log', page.locator('.control-panel'));
  await page.keyboard.press('Escape');

  // A busy server says when to ask again: what can be repeated is, and nobody sees it.
  const busyUrl = `${BASE}/api/v1/projects/${PROJECT}/settings`;
  expected.add(busyUrl);
  const asked = { GET: 0, PATCH: 0 };
  await page.route(busyUrl, (route) => {
    const method = route.request().method();
    asked[method] += 1;
    return asked[method] > 1 ? route.continue() : route.fulfill({
      status: 503, headers: { 'Retry-After': '0' }, contentType: 'application/json',
      body: '{"error":"database_busy","detail":"The database is busy with another change. Try again in a moment"}',
    });
  });
  const answers = await page.evaluate(async (p) => {
    const { request } = await import('/dev/js/core/api.js');
    const read = await request('GET', `/projects/${p}/settings`);
    const saved = await request('PATCH', `/projects/${p}/settings`, { json: { description: 'kept' } });
    return [read.name.length > 0, saved.description];
  }, PROJECT).catch((error) => [String(error)]);
  step('a busy database: the page asks again and loses nothing', answers[0] === true && answers[1] === 'kept'
       && asked.GET === 2 && asked.PATCH === 2, JSON.stringify([answers, asked]));
  await page.unroute(busyUrl);

  // A save the network loses: queued, shown, retried when the browser is back online.
  await drawBox(0.5);
  await page.route(saveUrl, (route) => route.fulfill({ status: 503, contentType: 'application/json', body: '{"detail":"Unavailable"}' }));
  await page.click('#approve-btn');
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('Not saved · will retry'));
  step('a server in trouble: queued, and not called offline', true);
  await page.unroute(saveUrl);
  await page.route(saveUrl, (route) => route.fulfill({ status: 507, json: { error: 'insufficient_storage', detail: 'The server has not enough disk space for this' } }));
  await page.click('#save-chip');
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('Server disk full · will retry'));
  step('a full disk on the server: said so, the edit kept and queued', true, (await chip.innerText()).replace(/\s+/g, ' '));
  await page.unroute(saveUrl);
  await page.route(saveUrl, (route) => route.abort('internetdisconnected'));
  await page.click('#save-chip');
  await page.waitForFunction(() => document.getElementById('save-chip')?.textContent.includes('Offline'));
  step('lost save: queued, and the chip says so', true, (await chip.innerText()).replace(/\s+/g, ' '));
  await shot('editor-offline', page.locator('.control-panel'));
  await page.unroute(saveUrl);
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  await page.waitForFunction(() => /Saved/.test(document.getElementById('save-chip')?.textContent ?? ''));
  step('lost save: sent once the browser is back online', true);

  // Leaving with unsaved edits asks first, in VisioFirm's dialog.
  await drawBox(0.2);
  await page.locator(`a[href="/projects/${PROJECT}/settings"]:visible`).first().click();
  const leave = page.locator('dialog.vf-dialog[open]');
  await leave.waitFor();
  step('leaving with unsaved edits: VisioFirm asks first', (await leave.textContent()).includes('Leave with unsaved edits?'));
  await shot('editor-leave', leave);
  await leave.locator('button', { hasText: 'Stay' }).click();
  step('leaving: Stay keeps the page and the edit', page.url().includes(`/annotation/${PROJECT}`)
       && (await chip.innerText()).includes('1 unsaved edit'));
  await page.click('#approve-btn');
  await page.waitForFunction(() => /Saved/.test(document.getElementById('save-chip')?.textContent ?? ''));

  // Someone else saves the image meanwhile: the next save is refused, not written over theirs.
  await page.evaluate(async (p) => {
    const url = `/api/v1/projects/${p}/images/frame0.png/annotations`;
    const { annotations } = await (await fetch(url)).json();
    const keep = annotations.map(({ label, type, bbox }) => ({ label, type, bbox }));
    keep.push({ label: 'person', type: keep[0].type, bbox: [4, 4, 30, 40] });
    await fetch(url, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ annotations: keep }) });
  }, PROJECT);
  await drawBox(0.6);
  await page.click('#approve-btn');
  const conflict = note('Not saved: someone changed frame0.png');
  await conflict.waitFor();
  step('conflict: refused (412), the edit kept, Compare & merge offered',
       (await conflict.textContent()).includes('kept in this tab')
       && await conflict.locator('button', { hasText: 'Compare & merge' }).count() === 1
       && await conflict.locator('button', { hasText: 'Overwrite' }).count() === 1);
  await shot('editor-conflict', page);
  await conflict.locator('button', { hasText: 'Compare & merge' }).click();
  await note('Their changes are in the image').waitFor();
  await settled(page);
  step('conflict: the merge settles it, no stale Retry left on the chip',
       !(await chip.innerText()).includes('Not saved') && await conflict.count() === 0, (await chip.innerText()).trim());
  // Two saves of the same edits at once (a double click) still leave nothing unsaved.
  await page.dblclick('#approve-btn');
  await page.waitForFunction(() => /^Saved/.test(document.getElementById('save-chip')?.textContent ?? ''));
  await settled(page);
  step('conflict: saved twice over, nothing counted unsaved', /^Saved/.test(await chip.innerText()), (await chip.innerText()).trim());
  const merged = await page.evaluate(async (p) => (await (await fetch(`/api/v1/projects/${p}/images/frame0.png/annotations`)).json()).annotations.length, PROJECT);
  step('conflict: merged, theirs and mine are both saved', merged === 5, `annotations=${merged}`);

  // ----------------------------------------------- deleting asks, in the kit
  await page.click('#viewport-btn-annotation');
  await page.locator('#image-grid .vb-cell').nth(1).hover();
  await page.locator('#image-grid .vb-cell').nth(1).locator('.vb-check').check();
  await page.click('#delete-images-btn');
  const dialog = page.locator('dialog.vf-dialog[open]');
  await dialog.waitFor();
  step('delete: VisioFirm confirms, naming the images', (await dialog.textContent()).includes('frame1.png'));
  await dialog.locator('button', { hasText: 'Cancel' }).click();
  await page.locator('#image-grid .vb-cell').nth(1).locator('.vb-check').uncheck();

  // ------------------------------------------------- export in the tray
  await page.click('#export-btn');
  await page.locator('.format-card[data-format="COCO"]').first().click();
  await axe('the export dialog', '#export-modal');
  await page.click('#next-export-button');
  await page.waitForSelector('#confirm-export:not([disabled])');
  const [download] = await Promise.all([page.waitForEvent('download'), page.click('#confirm-export')]);
  step('export: the dialog closes at once, the tray follows the export',
       await page.locator('#export-modal').isHidden());
  const exported = note('Exported COCO');
  await exported.waitFor();
  step('export: the file downloads, the note offers it again', download.suggestedFilename().endsWith('.zip')
       && await exported.locator('button', { hasText: 'Download' }).count() === 1, download.suggestedFilename());
  await shot('editor-exported', page.locator('.vf-tray'));
  await exported.locator('.vf-note__x').click();

  // One of the files is gone: what the server says of it is on the note, which stays.
  await page.route('**/exports', async (route) => {
    const answer = await route.fetch();
    const missing = JSON.stringify({ count: 5, names: ['gone1.png', 'gone2.png', 'gone3.png', 'gone4.png'] });
    await route.fulfill({ response: answer, headers: { ...answer.headers(), 'x-missing-files': missing } });
  });
  await page.click('#export-btn');
  await page.click('#export-modal .format-card[data-format="COCO"]');
  await page.click('#next-export-button');
  await page.waitForSelector('#confirm-export:not([disabled])');
  await page.click('#confirm-export');
  await exported.waitFor();
  const lacking = await exported.innerText();
  step('export: the note names files that are gone', /5 files not on the server or in its storage.*gone1\.png, gone2\.png, gone3\.png, …/.test(lacking)
       && lacking.includes('missing_files.txt'), lacking);
  await shot('editor-exported-lacking', page.locator('.vf-tray'));
  await page.unroute('**/exports');
  await exported.locator('.vf-note__x').click();

  // ------------------------------- pre-annotation: out of GPU memory, resumed on CPU
  const jobs = {};
  const job = (id, fields) => ({
    id, kind: 'preannotate', target: `preannotate:${PROJECT}`, state: 'pending', progress: 0, detail: null,
    result: null, started_at: null, eta_s: null, counts: null, error_code: null, incident: null, ...fields,
  });
  const started = [];
  await page.route(`${BASE}/api/v1/projects/${PROJECT}/predictions`, async (route) => {
    const body = route.request().postDataJSON();
    started.push(body);
    const id = `job-${started.length}`;
    jobs[id] = 0;
    await route.fulfill({ status: 202, contentType: 'application/json', body: JSON.stringify(job(id, {})) });
  });
  await page.route(`${BASE}/api/v1/jobs/job-*`, async (route) => {
    const id = route.request().url().split('/').pop();
    const poll = (jobs[id] += 1);
    const counts = (done) => ({ done, total: 3, items: 'images' });
    let status;
    if (id === 'job-1') {
      status = poll < 4 ? job(id, { state: 'running', progress: 33.3, detail: '1/3 images', counts: counts(1), eta_s: 20, started_at: 1 })
        : job(id, { state: 'failed', progress: 33.3, detail: 'The GPU ran out of memory.', counts: counts(1),
                    error_code: 'cuda_oom', incident: '7b1e9c03aa52', request_id: '9be02c11d4f0' });
    } else {
      status = poll < 2 ? job(id, { state: 'running', progress: 50, counts: { done: 1, total: 2, items: 'images' } })
        : job(id, { state: 'completed', progress: 100, result: {
            processed: 2, skipped: 1, skipped_images: ['c.png'], skipped_reasons: { 'This picture cannot be read': 1 }, predictions: 5,
          } });
    }
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(status) });
  });
  await page.click('#ai-preannotator-btn');
  await page.waitForSelector('#ai-preannotator-modal .pa-btn-primary:not([disabled])');
  await axe('the pre-annotation dialog', '#ai-preannotator-modal');
  await shot('preannotation-dialog', page.locator('#ai-preannotator-modal .modal-content, #ai-preannotator-modal > div').first());
  await page.click('#ai-preannotator-modal .pa-btn-primary');
  const card = page.locator('.vf-tray .vf-note[data-job="job-1"]');
  await card.locator('.vf-note__side', { hasText: '%' }).waitFor();
  step('pre-annotation: the dialog closes, a card follows the job', await page.locator('#ai-preannotator-modal').isHidden());
  const facts = await card.locator('.vf-note__meta').textContent();
  step('pre-annotation: the card counts images and the time left', facts.includes('1 / 3 images') && facts.includes('20 s left'), facts);
  await shot('preannotation-card', page.locator('.vf-tray'));
  const failed = page.locator('.vf-tray .vf-note[data-job="job-1"]:not([data-running])');
  await failed.waitFor();
  const failText = await failed.textContent();
  step('pre-annotation: the failure says where and why, with the incident',
       failText.includes('failed at image 2 / 3') && failText.includes('GPU ran out of memory') && failText.includes('Incident 7b1e9c03 · req 9be02c11')
       && await failed.locator('.vf-note__bar[aria-valuenow="33"]').count() === 1, failText.slice(0, 160));
  await shot('preannotation-oom', page.locator('.vf-tray'));
  await failed.locator('button', { hasText: 'Resume on CPU' }).click();
  await note('Added 5 suggestions').waitFor();
  step('Resume on CPU: the same run again, on the CPU', started.length === 2 && started[1].device === 'cpu'
       && started[1].model === started[0].model, JSON.stringify(started.map((b) => b.device)));
  const doneText = await note('Added 5 suggestions').textContent();
  step('pre-annotation: the images left out are named, with the reason',
       doneText.includes('1 image skipped: c.png. This picture cannot be read'), doneText.slice(0, 160));
  await shot('preannotation-done', page.locator('.vf-tray'));
  await note('Added 5 suggestions').locator('button', { hasText: 'Review suggestions' }).click();
  step('Review predictions: the grid, filtered to what needs review',
       await page.locator('.vb-filters [data-status="pre_annotated"].is-active').count() === 1);

  // A run going when the page loads is found again.
  await page.route(`${BASE}/api/v1/jobs`, (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify([job('job-9', { state: 'running', progress: 10, counts: { done: 1, total: 10, items: 'images' } })]),
  }));
  await page.reload();
  await settled(page);
  await page.locator('.vf-tray .vf-note[data-job="job-9"]').waitFor();
  step('reload: a running job is shown again in the tray', true);
  await page.unrouteAll({ behavior: 'ignoreErrors' });

  // ===================================================== the video editor
  await visit(page, `${BASE}/annotation/VideoDemo`);
  await page.waitForSelector('#save-chip');
  step('video editor: the save chip, and no title= tooltips', await page.locator('[title]').count() === 0,
       await page.locator('[title]').evaluateAll((all) => all.map((e) => e.outerHTML.slice(0, 120)).join(' | ')));
  await axe('the video editor');
  await shot('video-editor', page);

  // A tracking run whose video ends before its last frame, found going when the page loads.
  const track = (fields) => job('job-t', { kind: 'track', target: 'track:VideoDemo:1', ...fields });
  await page.route(`${BASE}/api/v1/jobs`, (route) => route.fulfill({ json: [track({ state: 'running', progress: 10 })] }));
  await page.route(`${BASE}/api/v1/jobs/job-t`, (route) => route.fulfill({
    json: track({ state: 'completed', progress: 100, detail: 'The video ended at frame 40 of 59', result: { frames: 39, stored: 39 } }),
  }));
  await page.reload();
  await note('Tracked 39 frames').waitFor();
  const tracked = await note('Tracked 39 frames').textContent();
  step('tracking: the card says that the video ended early', tracked.includes('The video ended at frame 40 of 59.'), tracked.slice(0, 160));
  await page.unrouteAll({ behavior: 'ignoreErrors' });
});
