/**
 * The History pane: what was done to the image since it was opened, and every
 * save of it, in one list of two parts.
 *
 * The first part is the undo stack itself. A click goes to that state; what
 * is undone stays listed, and a click does it again, until a new edit takes
 * its place. The second is the server's: who saved the final annotation or a
 * pass of their own, and when; a click opens it in its tab.
 */
import { historyStates, onHistoryChange, travel } from '../annotations.js';
import { onEdit } from '../drawing.js';
import { openSet, setsEnabled } from '../tabs.js';
import { api, toServer } from '../../core/api.js';
import { onShortcutsChange, keyOfAction } from '../../ui/keyboard/actions.js';
import { h, plural } from '../../core/dom.js';
import { isRecord } from '../../core/json.js';
import { onSaved } from '../shared/saves.js';
import { attributeLabel } from '../../ui/fields/index.js';
import { onAnnotationsChange } from '../state/image.js';
import { projectName } from '../state/page.js';
import { relativeTime } from '../../core/relativeTime.js';
import type { Annotation, SavedAnnotation } from '../../core/types.js';
import { keyCaps } from '../../ui/keyboard/keyCaps.js';
import { failedLine, loadingLine } from '../../ui/listState.js';
import { notify, notifyError } from '../../ui/tray.js';

/** The undo stack keeps this many states; older ones are gone (editor/annotations.ts). */
const KEPT = 50;
const REDRAW_MS = 150;

let filename = '';
let saves: SavedAnnotation[] = [];
let savesAre: 'loading' | 'read' | 'failed' = 'loading';
let timer = 0;
/** What turned each past state into the next: past states never change. */
const described = new WeakMap<Annotation[], { before: Annotation[]; text: string }>();

const pane = (): HTMLElement | null => document.getElementById('pane-history');

/**
 * An object as it compares: what a save sends of it. A copy read back from
 * the server has another id, its keys in another order and more derived
 * values, and showing its form gives it an empty set of attributes; none of
 * that is an edit.
 */
function printOf(annotation: Annotation): string {
    const { geometry, attributes, text_meta: meta, run_id: _run, ...sent } = toServer(annotation);
    const drawn = sent.bbox ?? sent.points ?? sent.keypoints ?? sent.box3d ?? sent.mask;
    return JSON.stringify([annotation.isPreannotation, sent, filledIn(attributes), filledIn(meta), drawn ? null : geometry],
                          (_, value: unknown) => (typeof value === 'number' ? Math.round(value * 1000) / 1000 : value));
}

/** The values of an object that has any, in one order. */
const filledIn = (values: unknown): Array<[string, unknown]> =>
    Object.entries(isRecord(values) ? values : {}).filter(([, value]) => value != null).sort(([a], [b]) => (a < b ? -1 : 1));

/** The objects of `a` that `b` does not have as they are. */
function without(a: readonly Annotation[], b: readonly Annotation[]): Annotation[] {
    const left = new Map<string, number>();
    for (const annotation of b) {
        const key = printOf(annotation);
        left.set(key, (left.get(key) ?? 0) + 1);
    }
    return a.filter((annotation) => {
        const key = printOf(annotation);
        const count = left.get(key) ?? 0;
        if (count) left.set(key, count - 1);
        return count === 0;
    });
}

function changed(before: Annotation, after: Annotation): string {
    if (before.label !== after.label) return `Changed ${before.label} to ${after.label}`;
    if (after.type === 'mask') return `Painted ${after.label}`;
    if (before.isPreannotation && !after.isPreannotation) return `Accepted ${after.label}`;
    const keys = [...new Set([...Object.keys(before.attributes ?? {}), ...Object.keys(after.attributes ?? {})])]
        .filter((key) => JSON.stringify(before.attributes?.[key]) !== JSON.stringify(after.attributes?.[key]));
    if (keys.length) return `Set ${keys.map((key) => attributeLabel(key).toLowerCase()).join(', ')} on ${after.label}`;
    if (before.rotation !== after.rotation && before.width === after.width) return `Rotated ${after.label}`;
    if ((before.x !== after.x || before.y !== after.y) && before.width === after.width && before.height === after.height) {
        return `Moved ${after.label}`;
    }
    return `Reshaped ${after.label}`;
}

/** What turned one state into the next, as one line. */
function describeStep(before: readonly Annotation[], after: readonly Annotation[]): string {
    const gone = without(before, after);
    const come = without(after, before);
    if (!gone.length && !come.length) return 'No change';
    if (gone.length === 1 && come.length === 1) return changed(gone[0], come[0]);
    const what = (list: Annotation[]): string => (list.length === 1 ? list[0].label : plural(list.length, 'object'));
    if (!gone.length) return `Added ${what(come)}`;
    if (!come.length) return `Deleted ${what(gone)}`;
    return `Changed ${plural(Math.max(gone.length, come.length), 'object')}`;
}

function stepText(before: Annotation[], after: Annotation[], past: boolean): string {
    const known = described.get(after);
    if (past && known?.before === before) return known.text;
    const text = describeStep(before, after);
    if (past) described.set(after, { before, text });
    return text;
}

function steps(): HTMLElement {
    const { states, at } = historyStates();
    const entries = states.map((state, index) => {
        const text = index ? stepText(states[index - 1], state, index !== at && index - 1 !== at)
            : states.length > KEPT ? 'Earlier edits' : 'Opened';
        const note = index > at ? 'undone' : index === at ? 'now' : '';
        return h('li', {}, h('button', {
            type: 'button', class: `ma-step${index > at ? ' is-undone' : ''}${index === at ? ' is-now' : ''}`,
            'aria-current': index === at ? 'step' : false, 'data-entry': `step-${index}`,
            onclick: () => goTo(index),
        }, h('span', { class: 'ma-step__text' }, text),
        h('span', { class: 'ma-step__note' }, note || String(state.length),
          note ? null : h('span', { class: 'vf-sr-only' }, state.length === 1 ? ' object' : ' objects'))));
    });
    return h('ol', { class: 'ma-steps', reversed: true }, ...entries.reverse());
}

function goTo(index: number): void {
    const { at } = historyStates();
    travel(index - at);
    render();
}

const SAVED: Record<SavedAnnotation['action'], string> = {
    started: 'Started', draft: 'Saved a draft', submitted: 'Submitted', approved: 'Approved', returned: 'Sent back',
    accepted: 'Accepted suggestions', edited: 'Edited objects', imported: 'Imported', merged: 'Merged a branch',
    restored: 'Undid the assistant\u2019s changes',
};

function saveEntry(save: SavedAnnotation): HTMLElement {
    const set = save.set_id === null ? 'Final' : save.mine ? 'Your annotation' : `${save.owner ?? 'Someone'}\u2019s annotation`;
    const who = `${save.user ?? 'A deleted account'}${save.agent ? ' (assistant)' : ''}`;
    const body = [
        h('span', { class: 'ma-avatar', 'aria-hidden': 'true' }, save.initials ?? '?'),
        h('span', { class: 'ma-save__body' },
            h('span', { class: 'ma-save__what' }, h('strong', {}, SAVED[save.action]),
                setsEnabled() ? h('span', { class: 'ma-save__set' }, set) : null),
            h('span', { class: 'ma-save__meta' },
                who, ` \u00b7 ${save.hidden ? 'hidden in blind mode' : plural(save.objects, 'object')} \u00b7 `,
                h('time', { datetime: save.saved_at }, relativeTime(save.saved_at)))),
    ];
    // With one annotation per image there is no other tab to open.
    return h('li', {}, setsEnabled() && !save.hidden
        ? h('button', { type: 'button', class: 'ma-save', 'data-entry': `save-${save.id}`, onclick: () => void show(save) }, ...body)
        : h('div', { class: 'ma-save' }, ...body));
}

async function show(save: SavedAnnotation, of = filename): Promise<void> {
    if (of !== filename) {
        notify({ tone: 'warn', title: `Open ${of} first`, body: 'That annotation is of another image than the one in view.' });
        return;
    }
    try {
        await openSet(save.set_id);
    } catch (error) {
        notifyError('Could not open that annotation', error, { retry: () => void show(save, of) });
    }
}

function render(): void {
    const host = pane();
    if (!host || host.hidden) return;
    // The list is drawn anew as edits and saves land: the focus stays on its entry.
    const focused = host.querySelector<HTMLElement>('[data-entry]:focus')?.dataset.entry;
    const keys = [['edit.undo', 'undo'], ['edit.redo', 'redo']]
        .map(([id, text]) => [keyOfAction(id), text]).filter(([key]) => key);
    const sections = [
        h('section', { class: 'ma-object__section' },
            h('div', { class: 'ma-object__section-head' },
                h('h2', { class: 'ma-section-title' }, 'Edits'),
                h('span', { class: 'ma-object__meta' },
                    ...keys.flatMap(([key, text]) => [keyCaps(key), ` ${text} `]))),
            steps()),
        h('section', { class: 'ma-object__section' },
            h('h2', { class: 'ma-section-title' }, 'Saves'),
            saves.length ? h('ol', { class: 'ma-saves' }, ...saves.map(saveEntry))
                : savesAre === 'loading' ? loadingLine('the saves')
                : savesAre === 'failed' ? failedLine('the saves', () => { savesAre = 'loading'; render(); void loadSaves(); })
                : h('p', { class: 'ma-muted' }, 'Not saved yet.')),
    ];
    // Left alone when nothing changed: a button replaced between press and release loses its click.
    if (sections.every((section, index) => host.children[index]?.isEqualNode(section))) return;
    host.replaceChildren(...sections);
    if (focused) host.querySelector<HTMLElement>(`[data-entry="${focused}"]`)?.focus({ preventScroll: true });
}

/** Soon rather than now, and never put off: a drag changes an object on every frame. */
function renderSoon(): void {
    if (timer || !pane() || pane()?.hidden) return;
    timer = window.setTimeout(() => {
        timer = 0;
        render();
    }, REDRAW_MS);
}

async function loadSaves(): Promise<void> {
    const of = filename;
    if (!of || !pane() || pane()?.hidden) return;
    try {
        const history = await api.images.history(projectName, of);
        if (of !== filename) return;
        saves = history.saves;
        savesAre = 'read';
        render();
    } catch (error) {
        // Of an image left since: its list is not in view.
        if (of !== filename) return;
        savesAre = 'failed';
        render();
        console.warn('Could not load the saves:', error);
    }
}

export function initHistoryPanel(): void {
    if (!pane()) return;
    window.addEventListener('vf:image-details', (event) => {
        filename = (event as CustomEvent<{ filename: string }>).detail.filename;
        saves = [];
        savesAre = 'loading';
        render();
        void loadSaves();
    });
    document.querySelector('.ma-rail-btn[data-pane="history"]')?.addEventListener('click', () => {
        render();
        void loadSaves();
    });
    onSaved(() => void loadSaves());
    onHistoryChange(renderSoon);
    onAnnotationsChange(renderSoon);
    onEdit(renderSoon);
    onShortcutsChange(renderSoon);
}
