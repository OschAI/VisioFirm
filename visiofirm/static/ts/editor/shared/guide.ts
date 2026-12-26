/**
 * The labelling guide in the editors: a button in the header, and the guide
 * itself in a dialog that opens by itself until this version has been read.
 *
 * "I have read it" tells the server, per person and per version, so a change
 * of the guide shows it again to everyone. Closing it another way only puts
 * it off: it opens again on the next visit, and the button keeps its mark.
 */
import { api } from '../../core/api.js';
import { segment } from '../../core/api/paths.js';
import { dialogIsOpen, h, requireId } from '../../core/dom.js';
import { relativeTime } from '../../core/relativeTime.js';
import type { Guide } from '../../core/types.js';
import { openDialog } from '../../ui/dialog.js';
import { notifyError } from '../../ui/tray.js';

/** A long day with the editor open sees a change within this. */
const STALE_MS = 60_000;

let project = '';
let writable = false;
let guide: Guide | null = null;
let readAt = 0;
let dialog: HTMLDialogElement | null = null;
/** The version this page already opened by itself. */
let offered: number | null = null;

const unread = (): boolean => Boolean(guide?.guide.trim()) && guide?.version !== null && !guide?.acknowledged;

/** A line with its **bold** and `code`. */
function inline(text: string): Array<string | HTMLElement> {
    return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((part) => (
        /^\*\*[^*]+\*\*$/.test(part) ? h('strong', {}, part.slice(2, -2))
            : /^`[^`]+`$/.test(part) ? h('code', {}, part.slice(1, -1)) : part));
}

/** Headings, lists and paragraphs; everything else of the text is kept as written. */
function blocks(text: string): HTMLElement[] {
    return text.trim().split(/\n\s*\n/).flatMap((block) => {
        const out: HTMLElement[] = [];
        let items: HTMLElement[] = [];
        let lines: string[] = [];
        const flush = (): void => {
            if (lines.length) out.push(h('p', {}, ...inline(lines.join('\n'))));
            if (items.length) out.push(h('ul', {}, ...items));
            items = [];
            lines = [];
        };
        for (const line of block.split('\n')) {
            const heading = /^#{1,6}\s+(.*)$/.exec(line);
            const item = /^\s*[-*]\s+(.*)$/.exec(line);
            if (heading) {
                flush();
                out.push(h('h3', {}, ...inline(heading[1])));
            } else if (item) {
                if (lines.length) flush();
                items.push(h('li', {}, ...inline(item[1])));
            } else {
                if (items.length) flush();
                lines.push(line);
            }
        }
        flush();
        return out;
    });
}

function mark(): void {
    const button = document.getElementById('guide-btn');
    if (!button) return;
    button.classList.toggle('is-unread', unread());
    button.setAttribute('aria-label', unread() ? 'Labelling guide, not read yet' : 'Labelling guide');
}

async function refresh(): Promise<void> {
    readAt = Date.now();
    guide = await api.guide.get(project);
    mark();
}

/** Open the guide, read again from the server. */
export async function openGuide(): Promise<void> {
    if (dialog) return;
    try {
        await refresh();
    } catch (error) {
        notifyError('Could not load the labelling guide', error, { retry: () => void openGuide() });
        return;
    }
    if (guide && !dialog) await show(guide);
}

async function show(shown: Guide): Promise<void> {
    const written = shown.guide.trim();
    const changed = [
        shown.version ? `Version ${shown.version}` : null,
        shown.updated_at ? relativeTime(shown.updated_at) : null,
        shown.updated_by ? `by ${shown.updated_by}` : null,
    ].filter(Boolean).join(' \u00b7 ');
    const body = h('div', { class: 'vf-guide__body', tabindex: '0', role: 'document', 'aria-label': 'Guide' },
        ...written ? blocks(written) : [h('p', { class: 'ma-muted' }, 'This project has no labelling guide yet.')]);
    const asks = unread();
    const settings = writable
        ? h('a', { class: 'vf-btn vf-btn--ghost', href: `/projects/${segment(project)}/settings` },
            written ? 'Edit the guide' : 'Write one') : null;
    const close = h('button', { type: 'submit', class: 'vf-btn', value: '' }, asks ? 'Later' : 'Close');
    const read = asks ? h('button', { type: 'submit', class: 'vf-btn vf-btn--primary', value: 'ok' }, 'I have read it') : null;
    dialog = h('dialog', { class: 'vf-dialog vf-dialog--info vf-guide', 'aria-labelledby': 'vf-guide-title' },
        h('form', { class: 'vf-dialog__form', method: 'dialog' },
            h('div', { class: 'vf-dialog__head' },
                h('span', { class: 'vf-dialog__ico', 'aria-hidden': 'true' }, h('i', { class: 'fas fa-book-open' })),
                h('div', {}, h('h2', { id: 'vf-guide-title' }, 'Labelling guide'),
                    changed ? h('p', {}, changed) : null)),
            asks && shown.acknowledged_version !== null
                ? h('p', { class: 'vf-guide__new' }, 'The guide changed since you last read it.') : null,
            asks && shown.required
                ? h('p', { class: 'vf-guide__new' }, 'Read it before you annotate: until then nothing is saved.') : null,
            body,
            h('div', { class: 'vf-dialog__acts' }, settings, h('span', { class: 'vf-dialog__spacer' }), close, read)));
    // The text has the focus: the arrows scroll it, and Enter acknowledges nothing by accident.
    const answer = await openDialog(dialog, body);
    dialog = null;
    if (answer === 'ok' && shown.version !== null) await acknowledge(shown.version);
}

/** Whether a plugin's rule holds annotating back until this person has read the guide. */
export async function isGuideAwaited(): Promise<boolean> {
    try {
        if (!guide) await refresh();
    } catch {
        return false;
    }
    return Boolean(guide?.required) && unread();
}

async function acknowledge(version: number): Promise<void> {
    try {
        guide = await api.guide.acknowledge(project, version);
        mark();
        window.dispatchEvent(new Event('vf:guide-read'));
    } catch (error) {
        // Someone changed it meanwhile (409): the new version is what there is to read.
        notifyError('That was not recorded', error, { retry: () => void openGuide() });
    }
}

/** Show the guide when its version is new to this person, once per page. */
export async function offerGuide(fresh = false): Promise<void> {
    if (dialog || !project) return;
    try {
        if (fresh || !guide || Date.now() - readAt > STALE_MS) await refresh();
    } catch {
        // It is read again with the next image, and the button says what went wrong.
        return;
    }
    if (!guide || !unread() || guide.version === offered || dialogIsOpen()) return;
    offered = guide.version;
    await show(guide);
}

/** The header's Guide button, and the guide when it changes while the editor is open in another tab. */
export function initGuide(options: { project: string; writable: boolean }): void {
    ({ project, writable } = options);
    requireId('guide-btn').addEventListener('click', () => void openGuide());
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && guide) void offerGuide(true);
    });
}
