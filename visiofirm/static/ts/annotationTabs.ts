import { api, ApiError } from './api.js';
import { hideComparison, showComparison } from './compareView.js';
import { h, plural, query, readConfig, requireId } from './dom.js';
import { trackSave } from './editorSaves.js';
import {
    annotations, currentEditKey, currentImageKey, filenameOf, projectName, readOnly, setReadOnly,
} from './globals.js';
import { showOverflow, showPicked } from './ui/overflow.js';
import { setTip } from './ui/tooltip.js';
import { notify, notifyError } from './ui/tray.js';
import { approveLabel, approved } from './workflow.js';
import type { Annotation, AnnotationPage, AnnotationSet, AnnotationSets, AppConfig } from './types.js';

/**
 * The editor's tabs, in a project where several people annotate each image.
 *
 * Final is the image's annotation that exports and versions read. Mine is the
 * signed-in person's own pass, kept apart from it; every other person's pass
 * has a tab of its own, read-only, and blind mode hides them until you submit
 * yours. Compare lays the submitted passes over one another, for a reviewer
 * to merge into Final. The tab chosen stays chosen from one image to the
 * next, so an annotator works through the set in Mine and a reviewer in
 * another tab.
 */

export type View = { kind: 'compare' } | { kind: 'final' } | { kind: 'mine' } | { kind: 'other'; ownerId: number };

/** What a tab shows of one image: its kind, and the pass it holds, if there is one. */
interface Shown {
    kind: View['kind'];
    set: AnnotationSet | null;
}

/** The tab chosen, kept from one image to the next. */
let view: View = { kind: 'final' };
/** What it shows of the image in view: the final annotation, where that image has nothing for it. */
let shown: Shown = { kind: 'final', set: null };
let listed: AnnotationSets = { sets: [], blind: false, can_review: false };
let keepEdits: () => Promise<boolean> = async () => true;
let reloadImage: (options?: ReloadOptions) => Promise<unknown> = async () => undefined;

export interface ReloadOptions {
    /** The tab to show, instead of the one chosen. */
    tab?: View;
    /** Let go of the page's copy of the tab being shown, unsaved edits included. */
    fresh?: boolean;
}

/** One image as one tab shows it, read from the server and not yet in view. */
export interface TabRead {
    page: AnnotationPage;
    /** What the edits made in it go by: an image's tabs are edited and saved apart. */
    editKey: string;
    /** Put the tab in view. */
    adopt: () => void;
}

export const setsEnabled = (): boolean => readConfig<AppConfig>().annotationSets === true;

/** Compare needs a submitted pass, and every pass in sight. */
const comparable = ({ sets }: AnnotationSets): boolean =>
    sets.some((set) => set.status === 'submitted') && !sets.some((set) => set.hidden);

function shownBy(wanted: View, available: AnnotationSets): Shown {
    if (wanted.kind === 'mine') return { kind: 'mine', set: available.sets.find((set) => set.mine) ?? null };
    if (wanted.kind === 'compare' && comparable(available)) return { kind: 'compare', set: null };
    const other = wanted.kind === 'other'
        ? available.sets.find((set) => set.owner_id === wanted.ownerId && !set.hidden) : undefined;
    return other ? { kind: 'other', set: other } : { kind: 'final', set: null };
}

/** The tab shows the final annotation: what the browser's status reflects. */
export const showingFinal = (): boolean => shown.kind === 'final';

/** Read an image's annotations for `tab`, or the one chosen. */
export async function readTab(url: string, tab: View = view): Promise<TabRead> {
    const filename = filenameOf(url);
    if (!setsEnabled()) {
        return { page: await api.images.annotations(projectName, filename), editKey: `${url}#final`, adopt: () => undefined };
    }
    const available = await api.sets.list(projectName, filename);
    const next = shownBy(tab, available);
    const adopt = (): void => {
        view = tab;
        listed = available;
        shown = next;
        setReadOnly(next.kind === 'other' || next.kind === 'compare');
        renderTabs();
        if (next.kind !== 'compare') hideComparison();
    };
    const editKey = `${url}#${next.kind}${next.kind === 'other' ? next.set?.owner_id : ''}`;
    if (next.kind === 'compare') {
        const shapes = await showComparison(
            filename, available.can_review,
            (kept) => void approve(filename, kept).catch((error: unknown) => notifyError('Could not approve the merge', error)),
            () => void reloadImage());
        return { page: { annotations: shapes, preannotations: [], reviewed: false }, editKey, adopt };
    }
    if (next.set) {
        const annotations = await api.sets.annotations(projectName, next.set.id);
        return { page: { annotations, preannotations: [], reviewed: false }, editKey, adopt };
    }
    const page = await api.images.annotations(projectName, filename);
    // Before your own pass exists it starts from the predictions, as the final one does.
    return { page: next.kind === 'mine' ? { ...page, annotations: [], reviewed: false } : page, editKey, adopt };
}

/** Per image, the final annotation's ETag as the page's copy of it was read. */
const etags = new Map<string, string | null>();
/** Per image, the objects the server had then: what a merge tells their additions by. */
const bases = new Map<string, Set<string>>();

/** Attribute keys in a stable order, as the server stores them sorted. */
function sortedAttributes(attributes: Record<string, unknown> | undefined): Record<string, unknown> | undefined {
    if (!attributes) return attributes;
    return Object.fromEntries(Object.keys(attributes).sort().map((key) => [key, attributes[key]]));
}

/** The same object, to the pixel: the server's copy of a shape may differ in the decimals. */
export const geometry = (a: Annotation): string =>
    JSON.stringify([a.label, a.type, a.x, a.y, a.width, a.height, a.rotation, a.points, a.box3d,
                    a.keypoints, sortedAttributes(a.attributes), a.geometry],
                   (_, v: unknown) => (typeof v === 'number' ? Math.round(v) : v));

/** The page now holds the server's copy, `items`, read under `etag` (none: write whatever the server has). */
export function adoptEtag(filename: string, etag: string | null | undefined, items: Annotation[] = []): void {
    etags.set(filename, etag ?? null);
    bases.set(filename, new Set(items.map(geometry)));
}

/** The objects the server had when the page last read or saved `filename`. */
export const baseOf = (filename: string): Set<string> => bases.get(filename) ?? new Set<string>();

/**
 * Write the final annotation. The server refuses it (412) when someone
 * changed the image since the page read it, rather than lose their work.
 */
export async function saveFinal(filename: string, items: Annotation[], { draft = false } = {}): Promise<void> {
    const saved = await api.images.saveAnnotations(projectName, filename, items, { draft, ifMatch: etags.get(filename) });
    adoptEtag(filename, saved.etag, items);
}

/** Start your pass on an image; the one there already, when an earlier start went through and its answer was lost. */
async function startSet(filename: string): Promise<AnnotationSet> {
    try {
        return await api.sets.create(projectName, filename, 'blank');
    } catch (error) {
        if (!(error instanceof ApiError && error.status === 409)) throw error;
        const mine = (await api.sets.list(projectName, filename)).sets.find((set) => set.mine);
        if (!mine) throw error;
        return mine;
    }
}

/**
 * Writes your pass on the image in view, started on its first save, whatever
 * is in view by the time it is sent.
 */
function mySaver(filename: string): (items: Annotation[], submit: boolean) => Promise<void> {
    const sets = listed;
    return async (items, submit) => {
        const at = sets.sets.findIndex((set) => set.mine);
        const set = at < 0 ? await startSet(filename) : sets.sets[at];
        // Known from here on: a second save writes it, rather than start another.
        if (at < 0) sets.sets.push(set);
        const stored = await api.sets.save(projectName, set.id, items.filter((item) => !item.isPreannotation), submit);
        sets.sets[sets.sets.indexOf(set)] = stored;
        if (sets !== listed) return;
        shown = shownBy(view, listed);
        renderTabs();
    };
}

/**
 * Save what is in view as a draft of its tab, the final annotation or your
 * own pass, through the save chip; true once the server has it. Any other
 * tab is only looked at: it has nothing to save, and nothing of it is sent.
 */
export function saveDraft(what = `Draft, ${plural(annotations.length, 'object')}`): Promise<boolean> {
    if (shown.kind !== 'mine' && shown.kind !== 'final') return Promise.resolve(true);
    const filename = filenameOf(currentImageKey);
    // As they are now: what is edited before they are sent is the next save's.
    const items = structuredClone(annotations);
    const save = shown.kind === 'mine' ? mySaver(filename) : null;
    return trackSave(currentEditKey, what, true,
                     () => (save ? save(items, false) : saveFinal(filename, items, { draft: true })));
}

/** What submits `items` as your pass, where Final would approve them; null when another tab is in view. */
export function submitter(filename: string, items: Annotation[]): (() => Promise<void>) | null {
    if (shown.kind !== 'mine') return null;
    const save = mySaver(filename);
    return () => save(items, true);
}

/** Your own pass is in view, where the approve button submits it. */
export const showingMine = (): boolean => shown.kind === 'mine';

/** The annotation set whose item response the fields pane edits: 0 for Final, a pass's set id otherwise. */
export const responseSetId = (): number => shown.set?.id ?? 0;

/** The reviewer's merge becomes the image's final annotation, approved. */
async function approve(filename: string, kept: Annotation[]): Promise<void> {
    // It replaces what the passes were merged beside, whoever wrote that.
    adoptEtag(filename, null);
    await saveFinal(filename, kept);
    notify({ tone: 'ok', title: 'The final annotation is approved' });
    await reloadImage({ tab: { kind: 'final' }, fresh: true });
    approved();
}

function tab(label: string, active: boolean, onClick: () => void, ...extra: Array<Node | string>): HTMLButtonElement {
    return h('button', {
        type: 'button', role: 'tab', class: `ma-tab${active ? ' is-active' : ''}`,
        'aria-selected': String(active), onclick: onClick,
    }, label, ...extra);
}

const state = (set: AnnotationSet): HTMLElement =>
    h('span', { class: `ma-tab__state ma-tab__state--${set.status}` }, set.status === 'submitted' ? 'submitted' : 'draft');

async function show(next: View): Promise<void> {
    // Edits that could not be kept stay where they are, with the tab.
    if (await keepEdits()) await reloadImage({ tab: next });
}

/** Show one set in its tab (null: the final annotation); false when blind mode keeps it from you. */
export async function openSet(setId: number | null): Promise<boolean> {
    const set = listed.sets.find((candidate) => candidate.id === setId);
    if (setId !== null && (!set || set.hidden)) return false;
    if (!set) await show({ kind: 'final' });
    else await show(set.mine ? { kind: 'mine' } : { kind: 'other', ownerId: set.owner_id });
    return true;
}

function renderTabs(): void {
    const mine = listed.sets.find((set) => set.mine);
    const tabs: HTMLElement[] = [];
    if (comparable(listed)) tabs.push(tab('Compare', shown.kind === 'compare', () => void show({ kind: 'compare' })));
    tabs.push(tab('Final', shown.kind === 'final', () => void show({ kind: 'final' })));
    // Your pass starts on its first save: until then the tab offers to start one.
    if (readConfig<AppConfig>().canWrite) tabs.push(mine
        ? tab('Mine', shown.kind === 'mine', () => void show({ kind: 'mine' }), state(mine))
        : tab('+ My annotation', shown.kind === 'mine', () => void show({ kind: 'mine' })));
    for (const set of listed.sets.filter((s) => !s.mine)) {
        const button = tab(set.owner, shown.set === set, () => void show({ kind: 'other', ownerId: set.owner_id }), state(set));
        if (set.hidden) {
            button.disabled = true;
            setTip(button, 'Blind mode: submit your own annotation to see this one');
            button.classList.add('is-hidden');
        }
        tabs.push(button);
    }
    const strip = requireId('annotation-tabs');
    strip.replaceChildren(...tabs);
    showPicked(strip);

    const approve = requireId<HTMLButtonElement>('approve-btn');
    approve.textContent = shown.kind === 'mine' ? (mine?.status === 'submitted' ? 'Submit again' : 'Submit') : approveLabel();
    requireId('annotation-view').classList.toggle('is-readonly', readOnly);
    query('.class-selector', requireId('annotation-view')).inert = readOnly;
}

/**
 * ``keep`` saves the current image's unsaved edits as a draft of the tab in
 * view, false when they could not be; ``reload`` shows the image again, from
 * the server, in the tab it is told.
 */
export function initAnnotationTabs(keep: () => Promise<boolean>, reload: typeof reloadImage): void {
    keepEdits = keep;
    reloadImage = reload;
    if (setsEnabled()) showOverflow(requireId('annotation-tabs'));
}
