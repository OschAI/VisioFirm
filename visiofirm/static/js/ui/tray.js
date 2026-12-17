/**
 * The activity tray: one place, bottom right, for everything that happens
 * in the background or just happened. It replaces the editor's green banner,
 * the video editor's toasts, `alert()` on a failure and the full-screen
 * overlay that froze the page during an export.
 *
 * - `notify` shows a note: a success goes by itself (with Undo where there
 *   is one); an error stays until dismissed and carries Retry and the id to
 *   quote to the administrator.
 * - `followJob` shows a server job as a card with progress, counts and time
 *   left, Hide and Cancel, and what to do with the result. Cards outlive the
 *   dialog that started the job, and `reattachJobs` finds running jobs again
 *   after a reload.
 * - `runTask` does the same for work the page itself waits on (an export).
 *
 * Nothing here blocks the page. New notes are read out through a live region.
 */
import { api, ApiError, waitForJob } from '../api.js';
import { incidentRef } from '../errorReporter.js';
import { h } from '../dom.js';
import { setTip } from './tooltip.js';
const ICONS = {
    ok: 'fa-check', info: 'fa-circle-info', warn: 'fa-triangle-exclamation', error: 'fa-triangle-exclamation',
};
const TONE_CLASS = { ok: 'vf-note--ok', info: '', warn: 'vf-note--warn', error: 'vf-note--error' };
const SUCCESS_MS = 6000;
const UNDO_MS = 10000;
const POLL_MS = 1000;
// ------------------------------------------------------------------ the tray
let tray = null;
let head = null;
let live = null;
function theTray() {
    if (tray?.isConnected)
        return tray;
    const toggle = h('button', { type: 'button', onclick: () => showHidden() });
    head = h('div', { class: 'vf-tray__head' }, h('b', {}, 'Activity'), h('span', {}), toggle);
    live = h('div', { class: 'vf-sr-only', 'aria-live': 'polite', 'aria-atomic': 'true' });
    tray = h('section', { class: 'vf-tray', 'aria-label': 'Activity' }, head, live);
    document.body.append(tray);
    return tray;
}
/** Read a change out to screen readers; the cards themselves are not live, or progress would chatter. */
function announce(text) {
    theTray();
    live.textContent = '';
    window.setTimeout(() => { live.textContent = text; }, 50);
}
const cards = () => Array.from(theTray().querySelectorAll('.vf-note'));
function showHidden() {
    cards().forEach((card) => { card.hidden = false; });
    refreshHead();
}
/** "Activity · 2 running", shown once there are jobs, with a way back to hidden cards. */
function refreshHead() {
    if (!head)
        return;
    const all = cards();
    const running = all.filter((card) => card.dataset.running === 'true').length;
    const hidden = all.filter((card) => card.hidden).length;
    head.hidden = running === 0 && hidden === 0;
    head.children[1].textContent = running ? `· ${running} running` : '';
    const toggle = head.querySelector('button');
    toggle.hidden = hidden === 0;
    toggle.textContent = `Show ${hidden} hidden`;
    tray.hidden = all.length === 0;
}
// ------------------------------------------------------------------ the notes
const short = (id) => id.slice(0, 8);
/** "Incident a41f2c19 · req 9be02c11", with a button that copies both in full. */
function refsChip({ requestId, incident }) {
    const primary = incident ?? requestId;
    if (!primary)
        return null;
    const text = `Incident ${short(primary)}${incident && requestId ? ` · req ${short(requestId)}` : ''}`;
    const full = [incident ? `incident ${incident}` : '', requestId ? `request ${requestId}` : ''].filter(Boolean).join(' · ');
    const copy = h('button', { type: 'button', 'aria-label': `Copy ${full}` }, h('i', { class: 'far fa-copy', 'aria-hidden': 'true' }));
    setTip(copy, 'Copy');
    copy.addEventListener('click', () => {
        void navigator.clipboard?.writeText(full).then(() => {
            setTip(copy, 'Copied');
            announce('Copied');
        });
    });
    return h('span', { class: 'vf-ref' }, text, copy);
}
function actionButton(action, close) {
    return h('button', {
        type: 'button',
        class: `vf-btn ${action.primary ? 'vf-btn--primary' : ''}`.trim(),
        onclick: () => {
            if (!action.keep)
                close();
            action.run();
        },
    }, action.icon ? h('i', { class: `fas ${action.icon}`, 'aria-hidden': 'true' }) : null, action.label);
}
/** Show a note in the tray. */
export function notify(options) {
    let timer = 0;
    const acts = h('div', { class: 'vf-note__acts' });
    const element = h('article', { class: `vf-note ${TONE_CLASS[options.tone]}`.trim() }, h('span', { class: 'vf-note__ico' }, h('i', { class: `fas ${ICONS[options.tone]}`, 'aria-hidden': 'true' })), h('b', { class: 'vf-note__title' }, options.title), h('button', { type: 'button', class: 'vf-note__x', 'aria-label': 'Dismiss', onclick: () => close() }, h('i', { class: 'fas fa-xmark', 'aria-hidden': 'true' })), h('p', { class: 'vf-note__body' }, options.body ?? ''), acts);
    const close = () => {
        window.clearTimeout(timer);
        element.remove();
        refreshHead();
    };
    acts.append(...(options.actions ?? []).map((a) => actionButton(a, close)));
    const refs = options.refs ? refsChip(options.refs) : null;
    if (refs)
        acts.append(refs);
    // A success goes by itself, waiting while it is being read or used; an
    // error, or a note with something to do besides Undo, stays.
    const undoOnly = options.actions?.every((a) => a.label === 'Undo') ?? true;
    if (options.tone !== 'error' && undoOnly) {
        const ms = options.timeoutMs ?? (options.actions?.length ? UNDO_MS : SUCCESS_MS);
        element.style.setProperty('--vf-note-ms', `${ms}ms`);
        element.append(h('span', { class: 'vf-note__timer', 'aria-hidden': 'true' }));
        let left = ms;
        let since = performance.now();
        const tick = () => {
            if (!element.matches(':hover, :focus-within'))
                left -= performance.now() - since;
            since = performance.now();
            if (left <= 0)
                close();
            else
                timer = window.setTimeout(tick, 250);
        };
        timer = window.setTimeout(tick, 250);
    }
    theTray().append(element);
    refreshHead();
    announce(`${options.title}. ${options.body ?? ''}`);
    return { element, close };
}
/** Why something failed, in the server's words when it gave some. */
function reasonOf(error) {
    if (error instanceof ApiError) {
        // A bug's message is only "unexpected"; say where it went instead.
        return error.status >= 500 && error.code === 'internal_error'
            ? 'An unexpected error occurred. The administrator can see it under Incidents.'
            : error.message;
    }
    if (error instanceof TypeError)
        return 'The server could not be reached.';
    return error instanceof Error ? error.message : String(error);
}
/** An error note: it stays, says why, offers Retry, and carries the id to quote. */
export function notifyError(title, error, { retry, actions = [], body } = {}) {
    return notify({
        tone: 'error',
        title,
        body: body ?? reasonOf(error),
        refs: incidentRef(error),
        actions: [...actions, ...(retry ? [{ label: 'Retry', icon: 'fa-rotate-right', run: retry }] : [])],
    });
}
function timeLeft(seconds) {
    if (seconds < 60)
        return `about ${Math.max(1, Math.round(seconds / 5) * 5)} s left`;
    return `about ${Math.round(seconds / 60)} min left`;
}
/** A running card, which becomes a note when the work ends. */
function runningCard(title, icon, cancel) {
    const bar = h('i');
    const barBox = h('div', { class: 'vf-note__bar', role: 'progressbar', 'aria-label': title,
        'aria-valuemin': '0', 'aria-valuemax': '100' }, bar);
    const side = h('span', { class: 'vf-note__side' });
    const meta = h('div', { class: 'vf-note__meta' });
    const heading = h('b', { class: 'vf-note__title' }, title);
    const hide = h('button', { type: 'button', class: 'vf-btn', onclick: () => { element.hidden = true; refreshHead(); } }, 'Hide');
    const acts = h('div', { class: 'vf-note__acts' }, hide);
    if (cancel) {
        acts.append(h('button', { type: 'button', class: 'vf-btn vf-btn--ghost vf-note__cancel', onclick: cancel }, 'Cancel'));
    }
    const element = h('article', { class: 'vf-note', 'data-running': 'true' }, h('span', { class: 'vf-note__ico', 'aria-hidden': 'true' }, h('i', { class: `fas ${icon}` })), heading, side, barBox, meta, acts);
    theTray().append(element);
    refreshHead();
    announce(`${title} started`);
    let note = null;
    return {
        element,
        progress(percent, sideText, facts) {
            barBox.classList.toggle('is-indeterminate', percent === null);
            if (percent === null)
                barBox.removeAttribute('aria-valuenow');
            else {
                bar.style.width = `${Math.max(2, percent)}%`;
                barBox.setAttribute('aria-valuenow', String(Math.round(percent)));
            }
            side.textContent = sideText;
            meta.replaceChildren(...facts.map((fact) => h('span', {}, fact)));
        },
        finish(options) {
            // The note takes the card's place, so the tray does not jump.
            note ??= notify(options);
            // A failure keeps its bar, in red, where the work stopped.
            if (options.tone === 'error' && barBox.hasAttribute('aria-valuenow')) {
                note.element.querySelector('.vf-note__acts')?.before(barBox);
            }
            // Which job a note is about, for tests and scripts that follow one.
            if (element.dataset.job)
                note.element.dataset.job = element.dataset.job;
            element.replaceWith(note.element);
            refreshHead();
        },
    };
}
const following = new Set();
/** A poll that may pass: the network, a restarting server. */
const passing = (error) => !(error instanceof ApiError) || error.status >= 500 || error.status === 408 || error.status === 429;
/**
 * Follow a server job in a card until it ends; resolves with its final
 * status, or null when the job can no longer be found. A poll the network
 * loses is tried again, with backoff, while the job runs on.
 */
export async function followJob(job, view) {
    following.add(job.id);
    const card = runningCard(view.title(job), view.icon ?? 'fa-robot', () => { void api.jobs.cancel(job.id); });
    card.element.dataset.job = job.id;
    const show = (status) => {
        const loading = status.state === 'pending' || (status.progress === 0 && !status.counts);
        const facts = [
            status.counts ? `${status.counts.done} / ${status.counts.total} ${status.counts.items ?? ''}`.trim() : '',
            ...(view.meta ?? []),
            status.eta_s !== null ? timeLeft(status.eta_s) : '',
        ].filter(Boolean);
        card.progress(loading ? null : status.progress, loading ? '' : `${Math.round(status.progress)}%`, facts);
    };
    show(job);
    let final = null;
    for (let misses = 0; !final;) {
        try {
            final = await waitForJob(job.id, (status) => { misses = 0; show(status); }, POLL_MS);
        }
        catch (error) {
            if (!passing(error)) {
                card.finish({ tone: 'error', title: `${view.noun}: lost track of the job`, body: reasonOf(error), refs: incidentRef(error) });
                following.delete(job.id);
                return null;
            }
            misses += 1;
            await new Promise((resolve) => setTimeout(resolve, Math.min(30, 2 ** misses) * 1000));
        }
    }
    following.delete(job.id);
    if (final.state === 'completed') {
        // The job is done even if showing its result fails: the card must not spin on.
        const outcome = await Promise.resolve(view.done(final)).catch(() => ({ title: `${view.noun} finished` }));
        card.finish({ tone: 'ok', ...outcome });
    }
    else if (final.state === 'cancelled') {
        card.finish({ tone: 'info', title: `${view.noun} cancelled`, timeoutMs: SUCCESS_MS });
    }
    else {
        // "at image 31 / 48": where it stopped, when the work counts.
        const counts = final.counts;
        const at = counts && counts.done < counts.total
            ? ` at ${(counts.items ?? 'item').replace(/s$/, '')} ${counts.done + 1} / ${counts.total}` : '';
        card.finish({
            tone: 'error',
            title: `${view.noun} failed${at}`,
            body: final.detail ?? 'The job failed.',
            refs: { incident: final.incident, requestId: final.request_id },
            actions: [
                ...(view.failed?.(final) ?? []),
                ...(view.retry ? [{ label: 'Retry', icon: 'fa-rotate-right', run: view.retry }] : []),
            ],
        });
    }
    return final;
}
/** Find this person's running jobs again after a reload, and follow those `viewFor` knows. */
export async function reattachJobs(viewFor) {
    for (const job of await api.jobs.list()) {
        const active = job.state === 'pending' || job.state === 'running';
        const view = active && !following.has(job.id) ? viewFor(job) : null;
        if (view)
            void followJob(job, view);
    }
}
/** Run work the page waits on (an export) in a card, with Cancel; resolves null when cancelled or failed. */
export async function runTask(title, work, view) {
    const controller = new AbortController();
    const card = runningCard(title, view.icon ?? 'fa-box-archive', () => controller.abort());
    card.progress(null, '', []);
    try {
        const result = await work(controller.signal);
        card.finish({ tone: 'ok', ...view.done(result) });
        return result;
    }
    catch (error) {
        if (controller.signal.aborted) {
            card.finish({ tone: 'info', title: `${view.noun} cancelled`, timeoutMs: SUCCESS_MS });
        }
        else {
            card.finish({
                tone: 'error', title: `${view.noun} failed`, body: reasonOf(error), refs: incidentRef(error),
                actions: view.retry ? [{ label: 'Retry', icon: 'fa-rotate-right', run: view.retry }] : [],
            });
        }
        return null;
    }
}
//# sourceMappingURL=tray.js.map