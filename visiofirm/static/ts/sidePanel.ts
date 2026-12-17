import { api } from './api.js';
import { drawImage } from './annotationDrawing.js';
import { h, query, queryAll, readConfig, requireId } from './dom.js';
import { projectName } from './globals.js';
import { allColumns, relativeTime } from './gridColumns.js';
import { currentImageSummary } from './imageBrowser.js';
import { ISSUE_LABEL, categoryPicker, pickPoint, setPins } from './issuePins.js';
import type { AppConfig, ImageComment, IssueCategory, Point, ReviewFlag } from './types.js';
import { notifyError } from './ui/tray.js';

/**
 * The editor's right panel: the image's details, and its comments.
 *
 * Info shows every column the image browser has, filled the same way.
 * Comments are threads: a comment and its replies, resolved together once
 * dealt with; @username asks a member of the project's organisation. An
 * issue is a thread that says something is wrong, under a category; the
 * agents' review flags show among them. A thread may be pinned to a point of
 * the image, where a numbered dot marks it. The
 * panel folds to its rail and remembers that, per browser.
 */

const FOLDED_KEY = 'vf-side-panel-folded';
/** Info repeats neither the row number nor the thumbnail. */
const NOT_INFO = new Set(['index', 'thumbnail']);

let filename = '';
let replyTo: ImageComment | null = null;
/** The category of the issue being written; null for a plain comment. */
let issue: IssueCategory | null = null;
let pinnedAt: Point | null = null;
let markCategory: (chosen: IssueCategory | null) => void = () => {};
/** Whether the image in view has pins drawn, so a reload with none need not redraw it. */
let pinsShown = false;

export function showPane(name: string, unfold = true): void {
    for (const pane of queryAll<HTMLElement>('.ma-pane', requireId('side-panel'))) pane.hidden = pane.dataset.pane !== name;
    for (const button of queryAll<HTMLElement>('.ma-rail-btn[data-pane]', requireId('side-panel'))) {
        button.classList.toggle('is-active', button.dataset.pane === name);
    }
    if (unfold) setFolded(false);
}

function setFolded(folded: boolean): void {
    requireId('side-panel').classList.toggle('is-folded', folded);
    localStorage.setItem(FOLDED_KEY, String(folded));
}

/** Fold the panel to its rail, or open it again. */
export function togglePanel(): void {
    setFolded(!requireId('side-panel').classList.contains('is-folded'));
}

async function renderInfo(): Promise<void> {
    const image = await currentImageSummary();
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

function couldNotLoad(error: unknown): void {
    notifyError('Could not load the comments', error, { retry: () => void loadComments().catch(couldNotLoad) });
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

async function loadComments(): Promise<void> {
    const shownFor = filename;
    const [comments, flags] = await Promise.all([
        api.comments.list(projectName, shownFor),
        // The flags need write access; a viewer sees the comments.
        readConfig<AppConfig>().canWrite ? api.flags.open(projectName, shownFor) : Promise.resolve([]),
    ]);
    if (shownFor !== filename) return;
    const threads = comments.filter((c) => c.parent_id === null);
    const open = threads.filter((c) => !c.resolved);
    const resolved = threads.filter((c) => c.resolved);
    const pinned = open.filter((c) => c.x !== null && c.y !== null);
    setPins(pinned.map((c, i) => ({ x: c.x ?? 0, y: c.y ?? 0, number: i + 1, issue: c.kind === 'issue' })));
    if (pinned.length || pinsShown) drawImage();
    pinsShown = pinned.length > 0;
    const thread = (head: ImageComment) => h('div', { class: 'ma-thread' },
        commentView(head, true, pinned.indexOf(head) + 1 || null),
        ...comments.filter((c) => c.parent_id === head.id).map((reply) => commentView(reply, false, null)));
    const shown: HTMLElement[] = open.length || flags.length
        ? [...flags.map(flagView), ...open.map(thread)]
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
        button.classList.toggle('is-active', (button.dataset.kind === 'issue') === (category !== null));
    }
    requireId('comment-categories').hidden = category === null;
    markCategory(category);
    requireId('comment-send').textContent = category === null ? 'Comment' : 'File issue';
}

function setPinned(point: Point | null): void {
    pinnedAt = point;
    requireId('comment-pin').classList.toggle('is-active', point !== null);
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
        requireId('comment-pin').classList.add('is-active');
        requireId('comment-pin-label').textContent = 'Click the image…';
        void pickPoint().then(setPinned);
    });
    setIssue(null);
}

/** Show the details and comments of the image just opened. */
export function showImageDetails(name: string): void {
    filename = name;
    startReply(null);
    // The image is drawn afresh once open: the last one's pins go with it.
    setPins([]);
    pinsShown = false;
    setPinned(null);
    void renderInfo();
    void loadComments().catch(couldNotLoad);
    window.dispatchEvent(new CustomEvent('vf:image-details', { detail: { filename: name } }));
}

export function initSidePanel(): void {
    const panel = requireId('side-panel');
    for (const button of queryAll<HTMLElement>('.ma-rail-btn[data-pane]', panel)) {
        button.addEventListener('click', () => showPane(button.dataset.pane));
    }
    showPane('comments');
    setFolded(localStorage.getItem(FOLDED_KEY) === 'true');
    requireId('side-panel-fold').addEventListener('click', togglePanel);
    initIssueForm();
    const form = requireId<HTMLFormElement>('comment-form');
    const body = query<HTMLTextAreaElement>('#comment-body', form);
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        const text = body.value.trim();
        if (!text) return;
        // A reply is a comment in its thread: kind and pin belong to the thread.
        const extra = replyTo ? {} : { issue: issue ?? undefined, at: pinnedAt ?? undefined };
        // What was typed stays in the box until it is posted.
        void api.comments.add(projectName, filename, text, replyTo?.id ?? null, extra).then(() => {
            body.value = '';
            startReply(null);
            setIssue(null);
            setPinned(null);
            return loadComments();
        }).catch((error: unknown) => notifyError('Comment not posted', error, { retry: () => form.requestSubmit() }));
    });
    // Ctrl+Enter sends, as in most chat boxes.
    body.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) form.requestSubmit();
    });
}
