/**
 * The save chip beside Approve: one control that always says what state the
 * work in view is in. Ten states: saved; n unsaved edits; saving; saved
 * moments ago; offline, a server that does not answer, has a full disk or is
 * in other trouble, all queued for a retry; signed out; not saved, with Retry.
 *
 * A click shows the last saves (or retries, after a failure). Changes of
 * state, not every edit counted, are read out.
 */
import { h } from '../core/dom.js';
import { placeNear, uid } from '../core/place.js';

/** Why a save is queued: the server cannot be reached, does not answer, has no room, or could not take it now. */
export type WaitsFor = 'offline' | 'silent' | 'full' | 'waiting';

export type SaveState =
    | { kind: 'clean' }
    | { kind: 'dirty'; edits: number }
    | { kind: 'saving' }
    | { kind: 'saved'; at: number; draft: boolean }
    | { kind: WaitsFor; queued: number }
    | { kind: 'signedout' }
    | { kind: 'error'; reason: string };

const WAITS: Record<WaitsFor, string> = { offline: 'Offline', silent: 'No answer', full: 'Server disk full', waiting: 'Not saved' };

export interface SaveLogEntry {
    at: number;
    /** "Approved, 14 objects", "Draft, 3 objects". */
    what: string;
    draft: boolean;
    ok: boolean;
}

export interface SaveChip {
    set(state: SaveState): void;
    readonly state: SaveState;
}

// "Saved · just now" settles into plain "Saved" after a minute.
const FRESH_MS = 60_000;
const LOG_SHOWN = 5;

function ago(at: number): string {
    const seconds = Math.round((Date.now() - at) / 1000);
    return seconds < 5 ? 'just now' : `${seconds} s ago`;
}

const clock = (at: number): string => new Date(at).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit', second: '2-digit' });

/** Put the chip in `host`. `retry` is what Retry does; `log` lists the saves of the work in view. */
export function mountSaveChip(host: HTMLElement, { retry, log }: { retry: () => void; log: () => SaveLogEntry[] }): SaveChip {
    const icon = h('span', { 'aria-hidden': 'true' });
    const label = h('span');
    const small = h('small');
    const panel = h('div', { class: 'vf-float vf-save-log', id: uid('vf-save-log'), role: 'dialog', 'aria-label': 'Last saves' });
    panel.popover = 'auto';
    const chip = h('button', { type: 'button', class: 'vf-save', id: 'save-chip', 'aria-haspopup': 'dialog',
                               popovertarget: panel.id }, icon, label, small);
    const live = h('span', { class: 'vf-sr-only', 'aria-live': 'polite' });
    host.append(chip, panel, live);

    let state: SaveState = { kind: 'clean' };
    let refresh = 0;

    function render(): void {
        window.clearTimeout(refresh);
        const kind = state.kind === 'saved' && Date.now() - state.at > FRESH_MS ? 'clean' : state.kind;
        chip.className = `vf-save vf-save--${kind}`;
        small.textContent = '';
        switch (state.kind) {
        case 'dirty':
            icon.className = 'vf-save__dot';
            label.textContent = `${state.edits} unsaved edit${state.edits === 1 ? '' : 's'}`;
            break;
        case 'saving':
            icon.className = 'vf-spin';
            label.textContent = 'Saving…';
            break;
        case 'saved':
            if (kind === 'clean') {
                icon.className = 'vf-save__dot';
                label.textContent = state.draft ? 'Draft saved' : 'Saved';
                break;
            }
            icon.className = 'fas fa-check';
            label.textContent = state.draft ? 'Draft saved' : 'Saved';
            small.textContent = `· ${ago(state.at)}`;
            refresh = window.setTimeout(render, 5000);
            break;
        case 'offline':
        case 'silent':
        case 'full':
        case 'waiting':
            icon.className = 'fas fa-cloud-arrow-up';
            label.textContent = `${WAITS[state.kind]} · will retry`;
            small.textContent = `· ${state.queued} queued`;
            break;
        case 'signedout':
            icon.className = 'fas fa-triangle-exclamation';
            label.textContent = 'Signed out · not saved';
            break;
        case 'error':
            icon.className = 'fas fa-triangle-exclamation';
            label.textContent = 'Not saved · Retry';
            break;
        default:
            icon.className = 'vf-save__dot';
            label.textContent = 'Saved';
        }
        chip.setAttribute('aria-label', state.kind === 'error'
            ? `Not saved: ${state.reason}. Retry` : `${label.textContent} ${small.textContent}`.trim());
    }

    function renderLog(): void {
        const entries = log().slice(-LOG_SHOWN).reverse();
        panel.replaceChildren(h('h2', {}, 'Last saves'), entries.length
            ? h('ol', {}, ...entries.map((entry) => h('li', { class: entry.ok ? '' : 'is-failed' },
                h('time', { datetime: new Date(entry.at).toISOString() }, clock(entry.at)), entry.what)))
            : h('p', {}, 'Nothing saved yet in this session.'));
    }

    // The chip opens the log as the panel's invoker; after a failure it retries instead.
    chip.addEventListener('click', (event) => {
        if (state.kind === 'error' || state.kind === 'signedout' || state.kind in WAITS) {
            event.preventDefault();
            retry();
        } else {
            renderLog();
        }
    });
    panel.addEventListener('toggle', (event) => {
        if ((event as ToggleEvent).newState === 'open') placeNear(panel, chip, 'top', 8, 'start');
    });
    render();

    return {
        get state() { return state; },
        set(next) {
            const changedKind = next.kind !== state.kind;
            state = next;
            render();
            // Each edit counted is not news; a new state is.
            if (changedKind && next.kind !== 'dirty') live.textContent = chip.getAttribute('aria-label') ?? '';
        },
    };
}
