/**
 * What the suites of the interface's own controls share: a page signed in, its
 * problems, screenshots, axe, the notes in the tray and a project.
 *
 * VF_SHOTS=<dir> saves screenshots there. Any console error, page error or
 * unexpected failed request fails the run.
 */
import AxeBuilder from '@axe-core/playwright';
import { mkdirSync } from 'node:fs';
import { png } from './png.mjs';
import { launch, settled } from './waits.mjs';

export const BASE = process.env.VF_BASE ?? 'http://127.0.0.1:8940';
export const PROJECT = 'FeedbackKit';
const SHOTS = process.env.VF_SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const problems = [];
const steps = [];
export function step(name, ok, detail = '') {
  steps.push(ok);
  console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${name.padEnd(60)} ${detail}`);
}

export const browser = await launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
export const page = await context.newPage();
// Responses the run asks for on purpose: a refused save, a lost one.
export const expected = new Set();
page.on('console', (m) => { if (m.type() === 'error' && !/status of (404|412|422|503|507)|ERR_INTERNET_DISCONNECTED/.test(m.text())) problems.push(`console: ${m.text()}`); });
page.on('pageerror', (e) => problems.push(`page error: ${e.message} ${e.stack?.split('\n')[1]?.trim() ?? ''}`));
page.on('response', (r) => {
  if (r.status() >= 400 && !expected.has(r.url())) problems.push(`${r.status()} ${r.url().replace(BASE, '')}`);
});

export async function shot(name, target = page) {
  if (!SHOTS) return;
  await settled(page);  // let a note finish sliding in
  await target.screenshot({ path: `${SHOTS}/${name}.png` });
}

/** No serious or critical axe violation on what is on screen now. */
export async function axe(name, include) {
  // Colours are measured as painted: let fade-ins finish (not the endless spinners).
  await page.evaluate(() => Promise.all(document.getAnimations()
    .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity)
    .map((a) => a.finished.catch(() => null))));
  let builder = new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']);
  if (include) builder = builder.include(include);
  const { violations } = await builder.analyze();
  const bad = violations.filter((v) => v.impact === 'serious' || v.impact === 'critical');
  step(`axe: ${name}`, bad.length === 0,
       bad.map((v) => `${v.id} (${v.nodes.length}): ${v.nodes.map((n) => n.target.join(' ')).join(', ')}: ${v.nodes[0].any[0]?.message ?? ''}`).join('; ').slice(0, 600));
}

export const tipText = () => page.evaluate(() => {
  const tip = document.getElementById('vf-tip');
  return tip?.matches(':popover-open') ? tip.textContent : null;
});
export const output = (id) => page.locator(`#${id}`).textContent();
export const note = (text) => page.locator('.vf-tray .vf-note', { hasText: text });
export const chip = page.locator('#save-chip');

await page.goto(`${BASE}/auth/login`);
await page.fill('input[name="identifier"]', 'pwuser');
await page.fill('input[name="password"]', 'pw-secret');
await Promise.all([page.waitForURL(/dashboard/), page.click('button[type="submit"]')]);

/** A project of its own, so the other sessions' data stays as they expect it. */
export async function makeProject() {
  expected.add(`${BASE}/api/v1/projects/${PROJECT}`);
  await page.evaluate(async ([project, files]) => {
    await fetch(`/api/v1/projects/${project}`, { method: 'DELETE' });
    const { upload_id: upload } = await (await fetch('/api/v1/uploads', { method: 'POST' })).json();
    const form = new FormData();
    for (const [name, bytes] of files) form.append('files', new Blob([new Uint8Array(bytes)], { type: 'image/png' }), name);
    await fetch(`/api/v1/uploads/${upload}/batch`, { method: 'POST', body: form });
    await fetch('/api/v1/projects', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: project, setup_type: 'Bounding Box', classes: ['car', 'person'], upload_id: upload }),
    });
  }, [PROJECT, [0, 1, 2].map((i) => [`frame${i}.png`, [...png(i, 320)]])]);
}

/** Run the suite, say how it went and end the process. */
export async function run(suite) {
  try {
    await suite();
  } catch (error) {
    step('ran without throwing', false, error.message.split('\n')[0]);
  }
  console.log('\n--- problems ---\n' + (problems.join('\n') || '  none'));
  const failedSteps = steps.filter((ok) => !ok).length;
  console.log(`\nRESULT: ${steps.length - failedSteps}/${steps.length} steps passed, ${problems.length} problems`);
  await browser.close();
  process.exit(failedSteps || problems.length ? 1 : 0);
}
