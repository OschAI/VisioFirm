/**
 * The assistant in a real browser: settings, the chat panel, approvals, undo,
 * the MCP setup and the administrator's switch.
 *
 * Runs against tests/e2e/serve.py, which also starts a scripted
 * OpenAI-compatible model on :8941 and points MCP installs at a throwaway
 * home directory. A single console error fails the session.
 */

import { launch, settled, visit } from './waits.mjs';
const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
const LLM = process.env.VF_LLM ?? 'http://127.0.0.1:8941/v1';
const PROJECT = 'PlaywrightDemo';

const consoleErrors = [];
const pageErrors = [];
const steps = [];
// Expected refusals (the switch test reads /agent/tools while agents are off).
const allowedStatus = new Set();

function step(name, ok, detail = '') {
  steps.push({ name, ok, detail });
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(56)} ${detail}`);
}

async function script(replies) {
  const res = await fetch(`${LLM}/_script`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(replies),
  });
  if (!res.ok) throw new Error(`could not script the fake model: ${res.status}`);
}

const browser = await launch();
const context = await browser.newContext({ viewport: { width: 1500, height: 950 } });
const page = await context.newPage();
page.on('console', (msg) => {
  if (msg.type() === 'error' && !/status of 40[34]/.test(msg.text())) consoleErrors.push({ url: page.url(), text: msg.text() });
});
page.on('pageerror', (err) => pageErrors.push({ url: page.url(), text: err.message }));
page.on('response', (res) => {
  if (res.status() >= 500) consoleErrors.push({ url: res.url(), text: `HTTP ${res.status()}` });
});
// The panel asks with VisioFirm's dialogs; a browser dialog is a regression.
page.on('dialog', (dialog) => {
  pageErrors.push({ url: page.url(), text: `native ${dialog.type()}: ${dialog.message()}` });
  void dialog.dismiss();
});

const panelText = () => page.locator('.vf-assistant-log').innerText();
async function waitForText(locator, text, timeout = 15000) {
  await locator.filter({ hasText: text }).first().waitFor({ timeout });
}

/** The notes in view leave the whole panel free, in a wide window and in narrow ones. */
async function notesKeepClear(what) {
  const seen = [];
  for (const [width, height] of [[1500, 950], [760, 800], [390, 760], [1500, 600]]) {
    await page.setViewportSize({ width, height });
    seen.push(await page.evaluate(() => {
      const panel = document.querySelector('.vf-assistant-panel').getBoundingClientRect();
      const tray = document.querySelector('.vf-tray').getBoundingClientRect();
      const apart = tray.right <= panel.left || tray.bottom <= panel.top;
      const inWindow = tray.left >= 0 && tray.top >= 0 && tray.width > 200 && tray.height > 30;
      return apart && inWindow ? '' : `${innerWidth}x${innerHeight}: ${[tray, panel].map((r) => [r.left, r.top, r.right, r.bottom].map(Math.round)).join(' on ')}`;
    }));
  }
  await page.setViewportSize({ width: 1500, height: 950 });
  step(`a note keeps clear of the open panel, ${what}`, seen.every((one) => !one), seen.filter(Boolean).join('; '));
}

try {
  // ------------------------------------------------------------------ sign in
  await visit(page, `${BASE}/auth/login`);
  await page.fill('input[name="identifier"]', 'pwuser');
  await page.fill('input[name="password"]', 'pw-secret');
  await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"], input[type="submit"]')]);
  await settled(page);
  step('no assistant button before an endpoint is configured',
       await page.locator('.vf-assistant-launcher').count() === 0);

  // ----------------------------------------------------------------- settings
  await page.click('.menu-icon');
  await page.click('a.assistant-settings');
  await page.waitForURL(/settings\/assistant/);
  await settled(page);
  step('settings page opens from the sidebar', await page.locator('h1', { hasText: 'Assistant' }).count() === 1);
  step('the install switch moved to Administration', await page.locator('#agents-toggle').count() === 0);
  step('chat card says the panel is hidden', (await page.locator('#providers-list').innerText()).includes('hidden'));

  await page.selectOption('#provider-preset', { label: 'Other' });
  await page.fill('#provider-form input[name="name"]', 'Scripted');
  await page.fill('#provider-form input[name="base_url"]', LLM);
  await page.fill('#provider-form input[name="model"]', 'fake-vision');
  await page.fill('#provider-form input[name="api_key"]', 'sk-e2e');
  await script([{ text: 'ready' }]);
  await page.click('#provider-form button[type="submit"]');
  await waitForText(page.locator('#providers-feedback .vf-flash-ok'), 'answered');
  step('adding an endpoint tests it', true, (await page.locator('#providers-feedback').innerText()).slice(0, 70));
  step('endpoint listed without its key',
       (await page.locator('#providers-list').innerText()).includes('fake-vision')
       && !(await page.content()).includes('sk-e2e'));
  await script([{ text: 'pong' }]);
  await page.locator('#providers-list button', { hasText: 'Test' }).click();
  await waitForText(page.locator('#providers-feedback .vf-flash-ok'), 'pong');
  step('Test button calls the endpoint', true);
  const moved = await page.evaluate(async () => {
    const [{ id, base_url: was }] = await (await fetch('/api/v1/agent/providers')).json();
    return { id, was };
  });
  const moveTo = (url) => page.evaluate(([id, base_url]) => fetch(`/api/v1/agent/providers/${id}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ base_url }),
  }).then((answer) => answer.status), [moved.id, url]);
  await moveTo('http://127.0.0.1:9/v1');
  await page.locator('#providers-list button', { hasText: 'Test' }).click();
  await waitForText(page.locator('#providers-feedback .vf-flash-error'), 'Could not reach');
  step('and says why nothing answers', true, await page.locator('#providers-feedback').innerText());
  await moveTo(moved.was);

  // --------------------------------------------------------------- the panel
  await visit(page, `${BASE}/dashboard/`);
  await page.locator('.vf-assistant-launcher').waitFor();
  step('assistant button appears once configured', true);

  await visit(page, `${BASE}/annotation/${PROJECT}`);
  // Open the image the scripted model will write to, so the reload can be checked.
  await page.locator('#image-grid .vb-cell[data-tip="shot0.png"]').click();
  await settled(page);
  await page.locator('.vf-assistant-launcher').click();
  step('panel opens, scoped to the project',
       (await page.locator('.vf-assistant-scope').innerText()) === PROJECT);
  await page.locator('.vf-assistant-sub .vf-sel__btn').click();
  const hints = await page.locator('.vf-assistant-sub .vf-sel__foot > *').allInnerTexts();
  step('the hints under a menu stand apart', hints.length === 3, hints.join(' | '));
  await page.keyboard.press('Escape');

  await script([
    { tools: [['list_images', { project: PROJECT, limit: 5 }]] },
    { tools: [['write_predictions', { project: PROJECT, image: 'shot0.png',
      predictions: [{ label: 'circle', bbox: [80, 90, 220, 220], confidence: 0.88 }] }]] },
    { tools: [['view_image', { project: PROJECT, image: 'shot0.png', overlay: 'predictions' }]] },
    { text: 'I proposed one circle on shot0.png. It is waiting for your review.' },
  ]);
  await page.fill('.vf-assistant-input', 'Label the circle on shot0');
  await page.keyboard.press('Enter');
  await waitForText(page.locator('.vf-msg-assistant'), 'waiting for your review', 20000);
  step('chat runs tools and answers', true);
  step('three tool calls shown', await page.locator('.vf-tool').count() === 3,
       (await page.locator('.vf-tool summary').allInnerTexts()).map((t) => t.trim().split(' ')[0]).join(', '));
  const shown = await page.locator('.vf-tool-images.inline img').count();
  step('the image the model looked at is shown', shown >= 1, `${shown} thumbnail(s)`);
  step('tokens counted', /tokens/.test(await page.locator('.vf-assistant-tokens').innerText()),
       await page.locator('.vf-assistant-tokens').innerText());
  const notice = page.locator('.vf-tray .vf-note', { hasText: 'The assistant changed this project' });
  if (await notice.count()) {
    await notesKeepClear('in the editor');
    await notice.locator('button', { hasText: 'Reload' }).click();
    step('editor offers to reload the changed image', true);
    // The reload must fetch from the server, not put back the cached copy.
    await page.waitForFunction(
      () => /of \d+ suggestion/.test(document.querySelector('#annotation-summary')?.textContent ?? '')).catch(() => {});
    const summary = await page.locator('#annotation-summary').innerText();
    step('reloading shows what the assistant wrote', /of 1 suggestion$/.test(summary), summary);
  } else {
    step('editor offers to reload the changed image', false, 'no notice shown');
  }

  // Destructive call: reject, then approve.
  await script([{ tools: [['discard_predictions', { project: PROJECT, images: ['shot0.png'] }]] }]);
  await page.fill('.vf-assistant-input', 'Discard that prediction');
  await page.keyboard.press('Enter');
  await page.locator('.vf-approval').first().waitFor();
  const preview = await page.locator('.vf-approval-preview').first().innerText();
  step('destructive call waits for approval, with a preview', /would/i.test(preview), preview.slice(0, 60));
  step('send is blocked while waiting', await page.locator('.vf-assistant-actions .vf-btn--primary').isDisabled());
  await script([{ text: 'Understood, I kept it.' }]);
  await page.locator('.vf-approval button', { hasText: 'Reject' }).click();
  await waitForText(page.locator('.vf-msg-assistant'), 'kept it');
  step('rejecting tells the model and keeps the data', (await panelText()).includes('kept it'));

  await script([
    { tools: [['discard_predictions', { project: PROJECT, images: ['shot0.png'] }]] },
    { text: 'Discarded.' },
  ]);
  await page.fill('.vf-assistant-input', 'Discard it after all');
  await page.keyboard.press('Enter');
  await page.locator('.vf-approval:not(.rejected)').last().waitFor();
  await page.locator('.vf-approval:not(.rejected) button', { hasText: 'Approve' }).last().click();
  await waitForText(page.locator('.vf-msg-assistant'), 'Discarded.');
  step('approving runs the call', true);

  // Undo the whole conversation.
  await script([
    { tools: [['write_predictions', { project: PROJECT, image: 'shot1.png',
      predictions: [{ label: 'square', bbox: [360, 150, 220, 230], confidence: 0.9 }] }]] },
    { text: 'Added a square.' },
  ]);
  await page.fill('.vf-assistant-input', 'Label shot1');
  await page.keyboard.press('Enter');
  await waitForText(page.locator('.vf-msg-assistant'), 'Added a square.');
  // As the server says it of a video's tracks; this project has images.
  await page.route('**/undo', async (route) => {
    const answer = await route.fetch();
    await route.fulfill({ response: answer, json: { ...await answer.json(), objects_without_track: 2, tracks_without_values: [7, 9] } });
  });
  await page.route('**/videos', (route) => route.fulfill({ json: [{ id: 1, name: 'street.mp4' }, { id: 2, name: 'yard.mp4' }] }));
  await page.route('**/videos/*/tracks', (route) => route.fulfill({ json: route.request().url().includes('/videos/2/')
    ? [{ id: 5, label: 'car' }, { id: 6, label: 'van' }, { id: 7, label: 'car' }] : [] }));
  await page.locator('.vf-assistant-head button[aria-label^="Undo"]').click();
  await page.locator('dialog.vf-dialog[open] button[type="submit"]').click();
  await waitForText(page.locator('.vf-msg-note'), 'Restored');
  await page.unroute('**/undo');
  await page.unroute('**/videos');
  await page.unroute('**/videos/*/tracks');
  step('undo restores what the conversation changed', true,
       (await page.locator('.vf-msg-note').last().innerText()));
  const undone = await page.locator('.vf-msg-note').last().innerText();
  step('undo says what became of the tracks', undone.includes('2 tracks came back without the values set on them: car #2 in yard.mp4, track 9.')
       && undone.includes('2 objects came back without a track'), undone);

  // A tool the page has no list of: what it stores is told by the server.
  const told = page.evaluate(() => new Promise((done) => {
    const tools = [];
    window.addEventListener('vf:annotations-changed', (event) => { tools.push(event.detail.tool); });
    window.addEventListener('e2e-told', () => done(tools.join()), { once: true });
  }));
  await script([
    { tools: [['view_image', { project: PROJECT, image: 'shot1.png' }]] },
    { tools: [['flag_for_review', { project: PROJECT, image: 'shot1.png', reason: 'Look again.' }]] },
    { text: 'Flagged shot1.' },
  ]);
  await page.fill('.vf-assistant-input', 'Flag shot1');
  await page.keyboard.press('Enter');
  await waitForText(page.locator('.vf-msg-assistant'), 'Flagged shot1.');
  await page.evaluate(() => window.dispatchEvent(new Event('e2e-told')));
  step('the page is told of what was stored, not of what was looked at', (await told) === 'flag_for_review', await told);

  // A job it starts and does not wait for. It is done at once, so the list of those that run still has it for the page.
  await page.route('**/api/v1/jobs', async (route) => {
    const id = /"job_id":\s*"([^"]+)"/.exec(await page.locator('.vf-assistant-log').textContent())?.[1];
    const job = id && await (await page.request.get(`${BASE}/api/v1/jobs/${id}`)).json();
    await route.fulfill({ json: job ? [{ ...job, state: 'running' }] : [] });
  });
  await script([
    { tools: [['bulk_images', { project: PROJECT, action: 'split', split: 'val', images: ['shot1.png'] }]] },
    { text: 'Started it.' },
  ]);
  await page.fill('.vf-assistant-input', 'Put shot1 into val');
  await page.keyboard.press('Enter');
  await page.locator('.vf-approval:not(.approved):not(.rejected) button', { hasText: 'Approve' }).click();
  await waitForText(page.locator('.vf-msg-assistant'), 'Started it.');
  const followed = await page.locator('.vf-note', { hasText: ': finished' }).waitFor().then(() => true, () => false);
  step('a bulk job it started is followed by the page', followed, (await page.locator('.vf-tray').innerText()).slice(0, 80));
  await page.unroute('**/api/v1/jobs');

  // Persisted across a reload.
  await page.reload();
  await settled(page);
  step('panel and conversation survive a reload',
       (await page.locator('#vf-assistant.open').count()) === 1 && (await panelText()).includes('Added a square'));

  // A project whose folder is not its name.
  await page.evaluate(() => fetch('/api/v1/projects', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: 'Street Scenes', setup_type: 'Bounding Box', classes: ['car'] }) }));
  await visit(page, `${BASE}/annotation/Street_Scenes`);
  await page.locator('#vf-assistant.open').waitFor();
  const scope = await page.locator('.vf-assistant-scope').innerText();
  step('the panel names a project, not its folder', scope === 'Street Scenes', scope);

  // ------------------------------------------- files in the chat, approvals
  // A project made from files given to the chat: the model only ever gets the upload id.
  await visit(page, `${BASE}/dashboard/`);
  await page.locator('#vf-assistant.open').waitFor();
  await page.locator('.vf-assistant-head button[aria-label="New conversation"]').click();
  const pngs = await page.evaluate(async () => Promise.all([0, 1].map(async (i) => {
    const canvas = Object.assign(document.createElement('canvas'), { width: 64, height: 48 });
    const g = canvas.getContext('2d');
    g.fillStyle = i ? '#c33' : '#33c';
    g.fillRect(8, 8, 40, 30);
    return Array.from(new Uint8Array(await (await new Promise((r) => canvas.toBlob(r, 'image/png'))).arrayBuffer()));
  })));
  await page.locator('.vf-assistant-panel input[data-files]').setInputFiles(
    pngs.map((bytes, i) => ({ name: `chat${i}.png`, mimeType: 'image/png', buffer: Buffer.from(bytes) })));
  await waitForText(page.locator('.vf-assistant-attachment'), '2 files attached');
  step('picked files upload and wait for the next message', true);

  let sentUpload = null;
  await page.route('**/agent/sessions/*/messages', async (route) => {
    const body = route.request().method() === 'POST' ? route.request().postDataJSON() : null;
    if (body?.upload_id) {
      sentUpload = body.upload_id;
      await script([
        { tools: [['create_project', { name: 'ChatMade', setup_type: 'Bounding Box', classes: ['car', 'truck'],
          upload_id: body.upload_id }]] },
        { text: 'Created ChatMade with 2 images.' },
      ]);
    }
    await route.continue();
  });
  await page.fill('.vf-assistant-input', 'Make a car project from these');
  await page.keyboard.press('Enter');
  // It only adds, so nobody is asked.
  await waitForText(page.locator('.vf-msg-assistant'), 'Created ChatMade', 20000);
  await page.unroute('**/agent/sessions/*/messages');
  step('the message carries the upload id', /^[0-9a-f]{32}$/.test(sentUpload ?? ''), sentUpload ?? 'none');
  step('the message shows what was attached',
       (await page.locator('.vf-msg-user .vf-msg-attachment').last().innerText()).includes('2 images'));
  step('attachment cleared once sent', await page.locator('.vf-assistant-attachment').isHidden());
  const made = await page.evaluate(async () => (await fetch('/api/v1/projects/ChatMade')).json());
  const card = page.locator('.project-card[data-project="ChatMade"]');
  await card.waitFor({ timeout: 5000 }).catch(() => {});
  step('the dashboard shows the new project by itself', await card.count() === 1);
  await card.locator('.menu-btn').click({ timeout: 3000 }).catch(() => {});
  step('and its menu works', await card.getByRole('menuitem', { name: 'Overview' }).isVisible());
  await page.keyboard.press('Escape');
  step('the project holds the attached images', made.image_count === 2, `${made.image_count} images`);

  // A setting is overwritten, so it waits; with nothing to count, the arguments are in view.
  await script([{ tools: [['set_labeling_guide', { project: 'ChatMade', guide: 'Tight boxes.' }]] }]);
  await page.fill('.vf-assistant-input', 'Write a guide');
  await page.keyboard.press('Enter');
  const newGuide = page.locator('.vf-approval:not(.approved):not(.rejected)').last();
  await newGuide.waitFor();
  step('a new guide asks first, and shows what with', await newGuide.locator('pre').isVisible()
       && /Tight boxes/.test(await newGuide.locator('pre').innerText()));
  await script([{ text: 'The guide is set.' }]);
  await newGuide.locator('button', { hasText: 'Approve' }).click();
  await waitForText(page.locator('.vf-msg-assistant'), 'The guide is set.');

  // Dropped files (and a folder's, walked) attach the same way, and can be taken back.
  await page.evaluate(() => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([new Uint8Array([137, 80, 78, 71])], 'dropped.png', { type: 'image/png' }));
    const panel = document.querySelector('.vf-assistant-panel');
    panel.dispatchEvent(new DragEvent('dragover', { dataTransfer: transfer, bubbles: true, cancelable: true }));
    panel.dispatchEvent(new DragEvent('drop', { dataTransfer: transfer, bubbles: true, cancelable: true }));
  });
  await waitForText(page.locator('.vf-assistant-attachment'), '1 file attached');
  step('dropping files on the panel attaches them', true);
  await page.locator('.vf-assistant-attachment button[aria-label="Remove the files"]').click();
  step('attached files can be removed', await page.locator('.vf-assistant-attachment').isHidden());

  // Removing a class and deleting a project wait for approval, described in words.
  await script([{ tools: [['delete_class', { project: 'ChatMade', name: 'truck' }]] }]);
  await page.fill('.vf-assistant-input', 'Remove the truck class');
  await page.keyboard.press('Enter');
  const classCard = page.locator('.vf-approval:not(.approved):not(.rejected)').last();
  await classCard.waitFor();
  const classPreview = await classCard.locator('.vf-approval-preview').innerText();
  step('removing a class asks first, in words', /Would remove the class “truck”/.test(classPreview), classPreview.slice(0, 60));
  await script([{ text: 'Removed truck.' }]);
  await classCard.locator('button', { hasText: 'Approve' }).click();
  await waitForText(page.locator('.vf-msg-assistant'), 'Removed truck.');
  const classes = await page.evaluate(async () => (await fetch('/api/v1/projects/ChatMade/classes')).json());
  step('approved: the class is gone', JSON.stringify(classes) === '["car"]', JSON.stringify(classes));

  await script([{ tools: [['delete_project', { project: 'ChatMade' }]] }]);
  await page.fill('.vf-assistant-input', 'Delete ChatMade');
  await page.keyboard.press('Enter');
  const projectCard = page.locator('.vf-approval:not(.approved):not(.rejected)').last();
  await projectCard.waitFor();
  const projectPreview = await projectCard.locator('.vf-approval-preview').innerText();
  step('deleting a project asks first, in words', /Would delete the project “ChatMade”: 2 images/.test(projectPreview),
       projectPreview.slice(0, 70));
  await script([{ text: 'Deleted ChatMade.' }]);
  await projectCard.locator('button', { hasText: 'Approve' }).click();
  await waitForText(page.locator('.vf-msg-assistant'), 'Deleted ChatMade.');
  const gone = await page.evaluate(async () => (await fetch('/api/v1/projects/ChatMade')).status);
  step('approved: the project is deleted', gone === 404, `HTTP ${gone}`);
  await card.waitFor({ state: 'detached', timeout: 5000 }).catch(() => {});
  step('and it leaves the dashboard by itself', await card.count() === 0);

  // ---------------------------------------------------------------------- MCP
  await visit(page, `${BASE}/settings/assistant`);
  step('MCP is off by default', !(await page.locator('#mcp-toggle').isChecked()));
  await page.locator('label.vf-switch:has(#mcp-toggle)').click();
  await page.locator('#mcp-body .vf-mcp-step').first().waitFor();
  await settled(page);
  const mcpText = await page.locator('#mcp-body').innerText();
  step('turning MCP on offers the setup', /MCP server installed|Install the MCP server/.test(mcpText),
       mcpText.split('\n')[0]);
  const installed = !mcpText.includes('Install the MCP server');
  if (!installed) {
    // visiofirm-mcp is not installed here (CI): the offer is what matters.
    step('offers to install the MCP server', await page.locator('#mcp-body button, #mcp-body code').count() > 0);
  } else {
    const clients = await page.locator('.vf-client').allInnerTexts();
    const names = ['Claude Code', 'Codex', 'Grok Build', 'Qwen Code', 'opencode', 'Hermes Agent', 'Claude Desktop'];
    step('lists the agents', names.every((n) => clients.some((c) => c.includes(n))), `${clients.length} clients`);
    if (process.env.E2E_SHOTS) await page.locator('#mcp-body').screenshot({ path: `${process.env.E2E_SHOTS}/assistant-mcp.png` });
    step('agents found on this machine are marked', clients.some((c) => c.includes('Qwen Code') && c.includes('found')));

    await page.locator('.vf-client', { hasText: 'Qwen Code' }).locator('button', { hasText: 'Connect' }).click();
    await waitForText(page.locator('#mcp-feedback .vf-flash-ok'), 'qwen-code', 30000);
    step('connects an agent in one click', true, (await page.locator('#mcp-feedback .vf-flash-ok').first().innerText()).slice(0, 70));
    await page.locator('.vf-client', { hasText: 'Qwen Code' }).locator('button', { hasText: 'Disconnect' }).waitFor();
    step('connected agent listed', (await page.locator('#mcp-body').innerText()).includes('MCP: Qwen Code'));
    await page.locator('.vf-client', { hasText: 'Qwen Code' }).locator('button', { hasText: 'Disconnect' }).click();
    // Exactly "Connect": "Disconnect" contains it, and the panel re-renders once the disconnect lands.
    await page.locator('.vf-client', { hasText: 'Qwen Code' }).getByRole('button', { name: 'Connect', exact: true })
      .waitFor();
    step('disconnects it again', true);
  }

  await page.locator('button', { hasText: 'Show configuration snippets' }).click();
  await page.locator('pre.vf-snippet').first().waitFor({ state: 'attached' });
  // Without visiofirm-mcp VisioFirm knows no agent by name: it gives the one form they all read.
  const [agent, form] = installed ? ['Claude Code', 'claude mcp add'] : ['Any MCP client', '"mcpServers"'];
  const snippet = await page.locator('details', { hasText: agent }).locator('pre').textContent();
  step('snippets carry a fresh token', /vfp_/.test(snippet) && snippet.includes(form), snippet.slice(0, 60));

  // ------------------------------------------------------------ admin switch
  allowedStatus.add(403);
  await visit(page, `${BASE}/admin/agents`);
  await page.locator('label.vf-switch:has(#agents-toggle)').click();
  await waitForText(page.locator('#agents-feedback'), 'Agents are off');
  await visit(page, `${BASE}/settings/assistant`);
  step('administrator turns agents off', !(await page.locator('#agents-banner').isHidden()));
  await visit(page, `${BASE}/dashboard/`);
  step('no assistant at all while agents are off',
       await page.locator('.vf-assistant-launcher').count() === 0 && await page.locator('.vf-assistant-panel').count() === 0);
  await visit(page, `${BASE}/admin/agents`);
  await page.locator('label.vf-switch:has(#agents-toggle)').click();
  await waitForText(page.locator('#agents-feedback'), 'Agents are on');
  await visit(page, `${BASE}/dashboard/`);
  await page.locator('#vf-assistant:not([hidden])').waitFor({ state: 'attached' });
  step('turning them back on restores the assistant', true);
  const atBottom = await page.evaluate(() => {
    const log = document.querySelector('.vf-assistant-log');
    return !log || !document.querySelector('#vf-assistant.open') || log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
  });
  step('reopened panel shows the latest messages', atBottom);
  if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/assistant-dashboard.png` });
} catch (error) {
  step('session completed', false, String(error).split('\n')[0]);
} finally {
  if (process.env.E2E_SHOTS) {
    await page.screenshot({ path: `${process.env.E2E_SHOTS}/assistant-last.png`, fullPage: true }).catch(() => {});
  }
  await browser.close();
}

step('no console errors', consoleErrors.length === 0, consoleErrors.map((e) => e.text).join(' | ').slice(0, 200));
step('no page errors', pageErrors.length === 0, pageErrors.map((e) => e.text).join(' | ').slice(0, 200));
const failed = steps.filter((s) => !s.ok);
console.log(`\n${steps.length - failed.length}/${steps.length} passed`);
process.exit(failed.length ? 1 : 0);
