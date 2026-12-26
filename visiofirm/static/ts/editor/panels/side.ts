import { api } from '../../core/api.js';
import { relativeTime } from '../../core/relativeTime.js';
import { h, queryAll, requireId, setPicked } from '../../core/dom.js';
import { followPanel } from '../canvasSize.js';
import { config, projectName, tasks } from '../state/page.js';
import { allColumns } from '../../project/browser/columns.js';
import { currentImageSummary } from '../../project/browser/opening.js';
import { ISSUE_LABEL, categoryPicker, pickPoint, setPins } from '../issuePins.js';
import type { ImageComment, IssueCategory, Point, ReviewFlag } from '../../core/types.js';
import { latest } from '../../core/latest.js';
import { failedLine, loadingLine } from '../../ui/listState.js';
import { notifyError } from '../../ui/tray.js';

/**
 * The editor's right panel: the image's details, and its comments.
 *
 * Info shows every column the image browser has, filled the same way.
 * Comments are threads: a comment and its replies, resolved together once
 * dealt with; @username asks a member of the project's organisation. An
 * issue is a thread that says something is wrong, under a category; the
 * agents' review flags show among them. A thread may be pinned to a point of
 * the image, where a numbered dot marks it.
 *
 * The panel folds to its rail, so that the image has the room. It remembers,
 * per browser, how the person left it; until then it is open where the
 * project's objects have something to fill in. What opens it for them, such as
 * an attribute that is missing or why an image was sent back, is not remembered.
 * It never opens or folds because an object is drawn or selected: that would
 * move the image under a person's hand.
 */

const FOLDED_KEY = 'vf-side-panel-folded';
/** The project's objects have attributes, joints or a text. */
const describesObjects = tasks.some(({ type, class_schemas: schemas = {} }) =>
    type === 'text_region' || type === 'keypoints' || Object.values(schemas).some(({ attributes, skeleton }) => attributes.length > 0 || Boolean(skeleton)));
/** Info repeats neither the row number nor the thumbnail. */
const NOT_INFO = new Set(['index', 'thumbnail']);

let filename = '';
let replyTo: ImageComment | null = null;
/** The category of the issue being written; null for a plain comment. */
let issue: IssueCategory | null = null;
let pinnedAt: Point | null = null;
let markCategory: (chosen: IssueCategory | null) => void = () => {};

export function showPane(name: string, unfold = true): void {
    for (const pane of queryAll<HTMLElement>('.ma-pane', requireId('side-panel'))) pane.hidden = pane.dataset.pane !== name;
    for (const button of queryAll<HTMLElement>('.ma-rail-btn[data-pane]', requireId('side-panel'))) {
        setPicked(button, button.dataset.pane === name);
    }
    if (unfold) setFolded(false);
}

function setFolded(folded: boolean): void {
    requireId('side-panel').classList.toggle('is-folded', folded);
    followPanel();
}

/** A guided tour shows the panel, and its bubble has room there beside the image. Not remembered. */
export const openPanelForTour = (): void => setFolded(false);

/** As the person left it. */
function foldAsLeft(): void {
    const left = localStorage.getItem(FOLDED_KEY);
    setFolded(left === null ? !describesObjects : left === 'true');
}

const rememberFolded = (folded: boolean): void => localStorage.setItem(FOLDED_KEY, String(folded));

/** Fold the panel to its rail, or open it again. */
export function togglePanel(): void {
    const folded = !requireId('side-panel').classList.contains('is-folded');
    setFolded(folded);
    rememberFolded(folded);
}

const paneShown = (): string => queryAll<HTMLElement>('.ma-pane', requireId('side-panel')).find(({ hidden }) => !hidden)?.dataset.pane ?? 'object';

/** The image that was sent back and opened with the reason, and the pane that was shown before it. */
let sentBack: { filename: string; pane: string } | null = null;

/** The image just opened was sent back: say why, whatever the panel showed, once for each time it is opened. */
export function showWhySentBack(name: string): void {
    if (name !== filename || sentBack?.filename === name) return;
    sentBack = { filename: name, pane: sentBack?.pane ?? paneShown() };
    showPane('comments');
    if (asked) showComments(asked);
}

/** An image after one that was sent back: the panel is again as it was before that. */
function leaveReason(): void {
    if (!sentBack) return;
    showPane(sentBack.pane, false);
    foldAsLeft();
    sentBack = null;
}

async function renderInfo(): Promise<void> {
    const shownFor = filename;
    const image = await currentImageSummary();
    if (shownFor !== filename) return;
    if (image?.stage === 'rework') showWhySentBack(shownFor);
    else leaveReason();
    if (!image) return;
    requireId('pane-info').replaceChildren(h('dl', { class: 'ma-info' }, ...allColumns()
        .filter((column) => !NOT_INFO.has(column.key))
        .flatMap((column) => {
            const value = h('dd', {});
            const filled = column.fill(value, image, 0);
            return [h('dt', {}, column.label), filled ? value : h('dd', { class: 'ma-muted' }, '–')];
        })));
}

/** The body as text, with each @mention picked out. */
function withMentions(comment: ImageComment): Array<Node | string> {
    return comment.body.split(/(@[A-Za-z0-9_.-]+)/).map((part) =>
        part.startsWith('@') && comment.mentions.includes(part.slice(1)) ? h('b', { class: 'ma-mention' }, part) : part);
}

function act(label: string, run: () => Promise<unknown>): HTMLButtonElement {
    return h('button', {
        type: 'button', class: 'ma-link',
        onclick: function retry(): void {
            void run().then(loadComments).catch((error: unknown) => notifyError(`Could not ${label.toLowerCase()} it`, error, { retry }));
        },
    }, label);
}

function issueTag(category: string): HTMLElement {
    return h('span', { class: 'wf-issue-tag' }, `Issue · ${category}`);
}

function commentView(comment: ImageComment, thread: boolean, pin: number | null): HTMLElement {
    return h('article', { class: `ma-comment${thread ? '' : ' ma-comment--reply'}` },
        h('header', {}, h('span', { class: 'ma-avatar' }, comment.initials ?? '?'), h('strong', {}, comment.author),
            h('time', { datetime: comment.created_at, class: 'ma-muted' }, relativeTime(comment.created_at))),
        comment.kind === 'issue' || pin !== null ? h('div', { class: 'wf-comment-tags' },
            comment.kind === 'issue' ? issueTag(ISSUE_LABEL[comment.category ?? 'other']) : null,
            pin !== null ? h('span', { class: 'wf-pin-ref' }, String(pin)) : null) : null,
        h('p', {}, ...withMentions(comment)),
        h('footer', {},
            thread && !comment.resolved ? h('button', {
                type: 'button', class: 'ma-link', onclick: () => startReply(comment),
            }, 'Reply') : null,
            thread ? act(comment.resolved ? 'Reopen' : 'Resolve',
                         () => api.comments.resolve(projectName, comment.id, !comment.resolved)) : null,
            comment.mine ? act('Delete', () => api.comments.remove(projectName, comment.id)) : null));
}

function startReply(comment: ImageComment | null): void {
    replyTo = comment;
    const note = requireId('comment-reply');
    note.hidden = comment === null;
    note.replaceChildren(...(comment ? [`Replying to ${comment.author} `,
        h('button', { type: 'button', class: 'ma-link', onclick: () => startReply(null) }, 'cancel')] : []));
    if (comment) requireId('comment-body').focus();
}

/** Ask for the comments of the image in view, saying so in their place. */
function openComments(): void {
    const of = filename;
    const list = requireId('comment-list');
    list.replaceChildren(loadingLine('the comments'));
    loadComments().catch((error: unknown) => {
        if (of !== filename) return;
        list.replaceChildren(failedLine('the comments', openComments));
        console.warn('Could not load the comments:', error);
    });
}

/** An agent's review flag, shown as the issue it is. */
function flagView(flag: ReviewFlag): HTMLElement {
    return h('div', { class: 'ma-thread' }, h('article', { class: 'ma-comment' },
        h('header', {}, h('span', { class: 'ma-avatar' }, 'AI'), h('strong', {}, flag.origin ?? 'Review flag'),
            h('time', { datetime: flag.created_at, class: 'ma-muted' }, relativeTime(flag.created_at))),
        h('div', { class: 'wf-comment-tags' }, issueTag('Flag')),
        h('p', {}, flag.reason),
        h('footer', {}, act('Resolve', () => api.flags.resolve(projectName, flag.id)))));
}

/** What was asked for of the image in view: null until it is here. */
interface Asked {
    comments: ImageComment[];
    flags: ReviewFlag[];
}
let asked: Asked | null = null;

async function loadComments(): Promise<void> {
    const shownFor = filename;
    const [comments, flags] = await Promise.all([
        api.comments.list(projectName, shownFor),
        // The flags need write access; a viewer sees the comments.
        config.canWrite ? api.flags.open(projectName, shownFor) : Promise.resolve([]),
    ]);
    if (shownFor !== filename) return;
    asked = { comments, flags };
    showComments(asked);
}

function showComments({ comments, flags }: Asked): void {
    const threads = comments.filter((c) => c.parent_id === null);
    const open = threads.filter((c) => !c.resolved);
    const resolved = threads.filter((c) => c.resolved);
    const pinned = open.filter((c) => c.x !== null && c.y !== null);
    setPins(pinned.map((c, i) => ({ x: c.x ?? 0, y: c.y ?? 0, number: i + 1, issue: c.kind === 'issue' })));
    const thread = (head: ImageComment) => h('div', { class: 'ma-thread' },
        commentView(head, true, pinned.indexOf(head) + 1 || null),
        ...comments.filter((c) => c.parent_id === head.id).map((reply) => commentView(reply, false, null)));
    // The issue that the reviewer filed with it is the last one.
    const reason = sentBack?.filename === filename ? open.filter(({ kind }) => kind === 'issue').pop() : undefined;
    const others = open.filter((c) => c !== reason);
    const shown: HTMLElement[] = open.length || flags.length
        ? [...reason ? [h('section', { class: 'wf-reason' }, h('h2', { class: 'ma-section-title' }, 'Sent back for rework'), thread(reason))] : [],
           ...flags.map(flagView), ...others.map(thread)]
        : [h('p', { class: 'ma-muted' }, 'No open comments on this image.')];
    if (resolved.length) {
        shown.push(h('details', { class: 'ma-resolved' }, h('summary', {}, `Resolved (${resolved.length})`),
                     ...resolved.map(thread)));
    }
    requireId('comment-list').replaceChildren(...shown);
    const badge = requireId('comments-badge');
    badge.hidden = open.length + flags.length === 0;
    badge.textContent = String(open.length + flags.length);
}

/** Plain comment or issue, and the issue's category. */
function setIssue(category: IssueCategory | null): void {
    issue = category;
    for (const button of queryAll<HTMLButtonElement>('#comment-kind [data-kind]')) {
        setPicked(button, (button.dataset.kind === 'issue') === (category !== null));
    }
    requireId('comment-categories').hidden = category === null;
    markCategory(category);
    requireId('comment-send').textContent = category === null ? 'Comment' : 'File issue';
}

function setPinned(point: Point | null): void {
    pinnedAt = point;
    setPicked(requireId('comment-pin'), point !== null);
    requireId('comment-pin-label').textContent = point ? `Pinned at ${point.x}, ${point.y}` : 'Pin to the image';
}

/** The comment form's kind switch, its categories and its pin. */
function initIssueForm(): void {
    for (const button of queryAll<HTMLButtonElement>('#comment-kind [data-kind]')) {
        button.addEventListener('click', () => setIssue(button.dataset.kind === 'issue' ? issue ?? 'other' : null));
    }
    markCategory = categoryPicker(requireId('comment-categories'), setIssue);
    requireId('comment-pin').addEventListener('click', () => {
        if (pinnedAt) {
            setPinned(null);
            return;
        }
        setPicked(requireId('comment-pin'), true);
        requireId('comment-pin-label').textContent = 'Click the image…';
        void pickPoint().then(setPinned);
    });
    setIssue(null);
}

/** The comments on their way, by their image, thread and text. */
const posting = new Set<string>();

/** The images opened: what is typed for one is not the next one's. */
const visits = latest();

/** Show the details and comments of the image just opened. */
export function showImageDetails(name: string): void {
    visits.begin();
    filename = name;
    asked = null;
    startReply(null);
    setPins([]);
    setPinned(null);
    void renderInfo();
    openComments();
    window.dispatchEvent(new CustomEvent('vf:image-details', { detail: { filename: name } }));
}

export function initSidePanel(): void {
    const panel = requireId('side-panel');
    for (const button of queryAll<HTMLElement>('.ma-rail-btn[data-pane]', panel)) {
        button.addEventListener('click', () => {
            showPane(button.dataset.pane ?? '');
            rememberFolded(false);
        });
    }
    showPane('object');
    foldAsLeft();
    requireId('side-panel-fold').addEventListener('click', togglePanel);
    initIssueForm();
    const form = requireId<HTMLFormElement>('comment-form');
    const body = requireId<HTMLTextAreaElement>('comment-body');
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        const text = body.value.trim();
        if (!text) return;
        // A reply is a comment in its thread: kind and pin belong to the thread.
        const extra = replyTo ? {} : { issue: issue ?? undefined, at: pinnedAt ?? undefined };
        const [image, parent, isLatest] = [filename, replyTo?.id ?? null, visits.watch()];
        // Pressed twice, it is posted once.
        const same = `${image}\n${parent}\n${text}`;
        if (posting.has(same)) return;
        posting.add(same);
        // Sent again as it was written, whatever image is in view by then.
        const post = (): Promise<void> => api.comments.add(projectName, image, text, parent, extra).then(async () => {
            // What was typed stays in the box until it is posted.
            if (body.value.trim() === text) body.value = '';
            // On another image by now, whose own comment may be under way.
            if (isLatest()) {
                startReply(null);
                setIssue(null);
                setPinned(null);
            }
            if (image === filename) await loadComments();
        }).catch((error: unknown): void => void notifyError(`Comment on ${image} not posted`, error, { retry: () => void post() }))
            .finally(() => posting.delete(same));
        void post();
    });
    // Ctrl+Enter sends, as in most chat boxes.
    body.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) form.requestSubmit();
    });
}
