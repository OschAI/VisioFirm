import { copyShapes } from '../core/annotypes/identity.js';
import { api, ApiError, contentOf } from '../core/api.js';
import { hideComparison, showComparison } from './compareView.js';
import { h, plural, requireId, requireQuery } from '../core/dom.js';
import { forgetLost, overOwn } from './shared/lostAnswers.js';
import { recognise } from './shared/matching.js';
import { answerSet, FINAL_ANSWERS, type AnswerSet } from './shared/itemResponse.js';
import { trackSave } from './shared/saves.js';
import { inView, setReadOnly } from './state/image.js';
import { config, filenameOf, projectName } from './state/page.js';
import { showOverflow, showPicked } from '../ui/overflow.js';
import { setTip } from '../ui/tooltip.js';
import { patchImage } from '../project/browser/images.js';
import type { Annotation, AnnotationPage, AnnotationSet, AnnotationSets, JsonValue, Stage } from '../core/types.js';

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
/** The image in view whose final annotation is approved; empty when it is not. */
let approvedImage = '';
let listed: AnnotationSets = { sets: [], blind: false, can_review: false };

export interface ReloadOptions {
    /** The tab to show, instead of the one chosen. */
    tab?: View;
    /** Let go of the page's copy of the tab being shown, unsaved edits included. */
    fresh?: boolean;
}

/** What the rest of the editor does for the tabs. */
export interface TabActions {
    /** Save the current image's unsaved edits as a draft of the tab in view; false when they could not be. */
    keep: () => Promise<boolean>;
    /** Show the image again, from the server, in the tab it is told. */
    reload: (options?: ReloadOptions) => Promise<unknown>;
    /** The words on the approve button, outside a pass of one's own. */
    approveLabel: () => string;
    /** Your pass has started: what else waited for it can be saved. */
    started: () => void;
    /** The reviewer's merge becomes the image's final annotation. */
    approveMerge: (filename: string, kept: Annotation[], fields: Record<string, JsonValue>) => void;
}

let actions: TabActions;

/** One image as one tab shows it, read from the server and not yet in view. */
export interface TabRead {
    page: AnnotationPage;
    /** What the edits made in it go by: an image's tabs are edited and saved apart. */
    editKey: string;
    /** Put the tab in view. */
    adopt: () => void;
}

export const setsEnabled = (): boolean => config.annotationSets === true;

/** What is in view may be changed, or only looked at: the tools and labels step aside with it. */
function allowEdits(allowed: boolean): void {
    setReadOnly(!allowed || config.canWrite === false);
    requireId('annotation-view').classList.toggle('is-readonly', inView.readOnly);
    requireQuery('.class-selector', requireId('annotation-view')).inert = inView.readOnly;
}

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

/** The passes are being compared: a press on their shapes is not for the object pane, which would cover the comparison. */
export const comparing = (): boolean => shown.kind === 'compare';

/** Read an image's annotations for `tab`, or the one chosen. */
export async function readTab(url: string, tab: View = view): Promise<TabRead> {
    const filename = filenameOf(url);
    if (!setsEnabled()) {
        const page = await api.images.annotations(projectName, filename);
        return { page, editKey: `${url}#final`, adopt: () => {
            allowEdits(true);
            approvedImage = page.reviewed ? filename : '';
        } };
    }
    const available = await api.sets.list(projectName, filename);
    const next = shownBy(tab, available);
    const adopt = (): void => {
        view = tab;
        listed = available;
        shown = next;
        approvedImage = '';
        allowEdits(next.kind === 'mine' || next.kind === 'final');
        renderTabs();
        if (next.kind !== 'compare') hideComparison();
    };
    const editKey = `${url}#${next.kind}${next.kind === 'other' ? next.set?.owner_id : ''}`;
    if (next.kind === 'compare') {
        const { shapes, show: showPanel } = await showComparison(
            filename, available.can_review,
            (kept, fields) => actions.approveMerge(filename, kept, fields),
            () => void actions.reload());
        return { page: { annotations: shapes, preannotations: [], reviewed: false }, editKey, adopt: () => { adopt(); showPanel(); } };
    }
    if (next.set) {
        const annotations = await api.sets.annotations(projectName, next.set.id);
        return { page: { annotations, preannotations: [], reviewed: false }, editKey, adopt };
    }
    const page = await api.images.annotations(projectName, filename);
    // Before your own pass exists it starts from the predictions, as the final one does.
    if (next.kind === 'mine') return { page: { ...page, annotations: [], reviewed: false }, editKey, adopt };
    return { page, editKey, adopt: () => {
        adopt();
        approvedImage = page.reviewed ? filename : '';
    } };
}

/** Per image, the final annotation's ETag as the page's copy of it was read. */
const etags = new Map<string, string | null>();
/** Per image, the objects the server had then: what a merge tells their changes from one's own by. */
const bases = new Map<string, Annotation[]>();

const lostKey = (filename: string): string => `image:${filename}`;

/** The page now holds the server's copy, read under `etag` (none: write whatever the server has); `items` are not edited after this. */
export function adoptEtag(filename: string, etag: string | null | undefined, items: Annotation[] = []): void {
    etags.set(filename, etag ?? null);
    forgetLost(lostKey(filename));
    bases.set(filename, items);
}

/** The next save of `filename` is over what the server has under this tag; the page has not taken it in. */
export function expectEtag(filename: string, etag: string): void {
    etags.set(filename, etag);
}

/** What a save of an image is checked against, and merged by. */
export interface Read {
    etag: string | null | undefined;
    objects: Annotation[];
}
export const readOf = (filename: string): Read => ({ etag: etags.get(filename), objects: baseOf(filename) });

/** The objects the server had when the page last read or saved `filename`. */
export const baseOf = (filename: string): Annotation[] => bases.get(filename) ?? [];

/**
 * Write the final annotation. The server refuses it (412) when someone
 * changed the image since the page read it, rather than lose their work.
 */
export async function saveFinal(
    filename: string, items: Annotation[], { draft = false, stage = null }: { draft?: boolean; stage?: Stage | null } = {},
): Promise<void> {
    const saved = await overOwn(lostKey(filename), () => contentOf(items),
        () => api.images.saveAnnotations(projectName, filename, items, { draft, stage, ifMatch: etags.get(filename) }),
        async () => {
            const { annotations, preannotations, etag } = await api.images.annotations(projectName, filename);
            const there = [...annotations, ...preannotations];
            return { content: contentOf(there), adopt: () => { recognise(items, there); adoptEtag(filename, etag, there); } };
        });
    adoptEtag(filename, saved.etag, items);
    if (!draft && filename === filenameOf(inView.url)) approvedImage = filename;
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

/** The passes being started: what is drawn and what is answered may both ask for the same one. */
const starting = new WeakMap<AnnotationSets, Promise<AnnotationSet>>();

/** Your pass on an image, started when there is none in `sets`. */
function ownSet(filename: string, sets: AnnotationSets): Promise<AnnotationSet> {
    const there = sets.sets.find((set) => set.mine);
    if (there) return Promise.resolve(there);
    const begun = starting.get(sets) ?? beginOwn(filename, sets).finally(() => starting.delete(sets));
    starting.set(sets, begun);
    return begun;
}

/** Known from then on: a second save writes it, rather than start another. */
async function beginOwn(filename: string, sets: AnnotationSets): Promise<AnnotationSet> {
    const set = await startSet(filename);
    sets.sets.push(set);
    showOwn(sets);
    if (sets === listed) actions.started();
    return set;
}

/** The tabs tell of your pass as it is now, if they are still those of its image. */
function showOwn(sets: AnnotationSets): void {
    if (sets !== listed) return;
    shown = shownBy(view, listed);
    renderTabs();
}

/**
 * Writes your pass on the image in view, started on its first save, whatever
 * is in view by the time it is sent.
 */
function mySaver(filename: string): (items: Annotation[], submit: boolean) => Promise<void> {
    const sets = listed;
    return async (items, submit) => {
        const set = await ownSet(filename, sets);
        const stored = await api.sets.save(projectName, set.id, items.filter((item) => !item.isPreannotation), submit);
        sets.sets[sets.sets.indexOf(set)] = stored;
        showOwn(sets);
    };
}

/**
 * Save what is in view as a draft of its tab, the final annotation or your
 * own pass, through the save chip; true once the server has it. Any other
 * tab is only looked at: it has nothing to save, and nothing of it is sent.
 */
export function saveDraft(what = `Draft, ${plural(inView.annotations.length, 'object')}`): Promise<boolean> {
    if (shown.kind !== 'mine' && shown.kind !== 'final') return Promise.resolve(true);
    const filename = filenameOf(inView.url);
    // As they are now: what is edited before they are sent is the next save's.
    const items = copyShapes(inView.annotations);
    const save = shown.kind === 'mine' ? mySaver(filename) : null;
    return trackSave(inView.editKey, what, true, async () => {
        if (save) {
            await save(items, false);
            return;
        }
        await saveFinal(filename, items, { draft: true });
        // One approved before stays so.
        patchImage(filename, {
            annotated: items.some((item) => !item.isPreannotation), predicted: items.some((item) => item.isPreannotation),
        });
    });
}

/**
 * Whether the tab in view is saved only when the person says so: an approved
 * image, which is not to change by a nudge while it is looked at, and a pass
 * of one's own that was submitted, as a draft takes the submission back. Such
 * a pass has no room either for the suggestions not decided on yet.
 */
export function isFinished(): boolean {
    if (shown.kind !== 'mine') return approvedImage === filenameOf(inView.url);
    return shown.set?.status === 'submitted' || inView.annotations.some((item) => item.isPreannotation);
}

/** What submits `items` as your pass, where Final would approve them; null when another tab is in view. */
export function submitter(filename: string, items: Annotation[]): (() => Promise<void>) | null {
    if (shown.kind !== 'mine') return null;
    const save = mySaver(filename);
    return () => save(items, true);
}

/** Your own pass is in view, where the approve button submits it. */
export const showingMine = (): boolean => shown.kind === 'mine';

/** Whose answers the fields pane edits: those of the pass in view, else the final ones. */
export function answersInView(): AnswerSet {
    if (shown.kind !== 'mine') return shown.set ? answerSet(shown.set.id) : FINAL_ANSWERS;
    const filename = filenameOf(inView.url);
    const sets = listed;
    return {
        name: 'mine',
        id: () => sets.sets.find((set) => set.mine)?.id ?? null,
        start: async () => (await ownSet(filename, sets)).id,
        // A pass that has started no longer offers the suggestions.
        mayStart: () => sets === listed && !isFinished(),
    };
}

function tab(label: string, active: boolean, onClick: () => void, ...extra: Array<Node | string>): HTMLButtonElement {
    return h('button', {
        type: 'button', role: 'tab', class: `ma-tab${active ? ' is-active' : ''}`,
        'aria-selected': String(active), onclick: onClick,
    }, label, ...extra);
}

const state = (set: AnnotationSet): HTMLElement =>
    set.status === 'submitted'
        ? h('span', { class: 'ma-tab__state ma-tab__state--submitted', 'data-tip': 'Submitted' },
            h('i', { class: 'fas fa-check', 'aria-hidden': 'true' }), h('span', { class: 'vf-sr-only' }, 'submitted'))
        : h('span', { class: 'ma-tab__state ma-tab__state--draft' }, 'draft');

async function show(next: View): Promise<void> {
    // Edits that could not be kept stay where they are, with the tab.
    if (await actions.keep()) await actions.reload({ tab: next });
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
    if (config.canWrite) tabs.push(mine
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
    approve.textContent = shown.kind === 'mine' ? (mine?.status === 'submitted' ? 'Submit again' : 'Submit') : actions.approveLabel();
}

export function initAnnotationTabs(given: TabActions): void {
    actions = given;
    if (setsEnabled()) showOverflow(requireId('annotation-tabs'));
}
