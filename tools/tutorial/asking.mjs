/**
 * What the chapters do with the assistant. No language model runs in a film: what it says and which tools
 * it calls is prepared here, and the film says so. The tools are VisioFirm's own and do their work.
 */
import { until } from './stage.mjs';

export const PREPARED = 'No language model runs in this film: its answers were written before. The tools it calls do their real work.';
export const MODEL = 'prepared-answers';

/** Off camera: the assistant is connected, as the chapter `assistant` shows. */
export const connect = (s) => s.api('iris', 'POST', '/agent/providers', { name: 'Local', base_url: s.seed.llm, model: MODEL });

/** Open the panel, or leave it open. */
export async function openAssistant(s) {
    const button = s.button('Open the assistant');
    if (await button.isVisible()) await s.click(button, { settle: 600 });
    await s.sees('.vf-assistant-input');
}

export const closeAssistant = (s) => s.click(s.button('Close', '.vf-assistant-head'), { settle: 500 });

const working = async (s) => (await s.page.locator('.vf-assistant-status').innerText()).startsWith('Working');
const scrolled = (s) => s.page.locator('.vf-assistant-log').evaluate((log) => { log.scrollTop = log.scrollHeight; });
const answers = (s) => s.page.locator('.vf-msg-assistant').count();

/** Send `text`. `calls` are the tools that it uses for that, `answer` what it says at the end. */
export async function ask(s, text, calls, answer) {
    const prepared = [...calls.map((call) => ({ tools: [call] })), { text: answer }];
    await fetch(`${s.seed.llm}/_script`, { method: 'POST', body: JSON.stringify(prepared) });
    s.answers = await answers(s);
    await s.type('.vf-assistant-input', text, { delay: 22 });
    await s.click('.vf-assistant-actions .vf-btn--primary', { settle: 200 });
}

/** Until it has said its last word, or asks for a yes. */
export async function answered(s) {
    await s.takes('the assistant answers', async () => await answers(s) > s.answers && !await working(s));
    await scrolled(s);
    await s.hold(900);
}

const CARD = '.vf-approval:not(.approved):not(.rejected)';

/** The card that asks before something is deleted. */
export async function card(s) {
    await s.takes('it asks first', () => s.page.locator(CARD).last().isVisible());
    await scrolled(s);
    return s.page.locator(CARD).last();
}

/** Say yes on the card, or no, and hear what it says to that. */
export async function decide(s, yes = true) {
    await s.click(s.button(yes ? 'Approve' : 'Reject', CARD), { settle: 300 });
    await answered(s);
}

/** Say yes on the card, the `count`th of the conversation, when it goes on to the next tool. */
export async function approve(s, count) {
    await s.click(s.button('Approve', CARD), { settle: 300 });
    await until('it is approved', async () => await s.page.locator('.vf-approval.approved').count() === count);
}

/** What the assistant changed is on the server: take it into the editor, as its notice offers. */
export async function takeChanges(s) {
    await s.click(s.button('Reload'), { settle: 600 });
}

/** Ask to be told when the work is over that it started in the background. */
export async function untilDone(s, answer) {
    const started = await s.page.locator('.vf-tool-result').last().textContent();
    const [, job] = started.match(/"(?:job_)?id": ?"(\w+)"/);
    await ask(s, 'Tell me when it is done.', [['wait_job', { job_id: job, timeout: 300 }]], answer);
    await answered(s);
}
