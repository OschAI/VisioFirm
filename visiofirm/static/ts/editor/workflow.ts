import { showWhySentBack } from './panels/side.js';
import { showingMine } from './tabs.js';
import { api } from '../core/api.js';
import { byId, h, initPopover, query, queryAll, requireId, setPicked } from '../core/dom.js';
import { config, projectName } from './state/page.js';
import { STAGE_LABEL, holderName } from '../project/browser/columns.js';
import { filters } from '../project/browser/filters.js';
import { patchImage } from '../project/browser/images.js';
import { showImage } from '../project/browser/opening.js';
import { selectedImageUrls } from '../project/browser/selection.js';
import { imageIndex, reloadImages } from '../project/browser/source.js';
import { chooseSegment } from '../project/browser/toolbar.js';
import { categoryPicker } from './issuePins.js';
import type { ImageTask, IssueCategory, QueueKind, QueueOrder, Stage } from '../core/types.js';
import { ApiError } from '../core/errorReporter.js';
import { latest } from '../core/latest.js';
import { isGuideAwaited } from './shared/guide.js';
import { notify, notifyError } from '../ui/tray.js';

/**
 * The team workflow in the editor and the grid, in a shared project.
 *
 * Opening an image claims it: a soft claim, renewed every two minutes while
 * the image stays open and given up when it closes, so the others see who is
 * on it and their queues pass it by. It never stops anyone saving. The bar
 * gets Skip, Next task and, for a reviewer, Reject; in a queue, submitting or
 * accepting moves on to the next task. The grid gets the person's queues as
 * filters, and a reviewer an Assign action for the selected images.
 */

/** Well inside the server's ten minutes, so a claim survives a missed beat or two. */
const HEARTBEAT_MS = 2 * 60 * 1000;

let task: ImageTask | null = null;
/** The queue being worked through, picked in the grid or by Next task. */
let queue: QueueKind | null = null;
/** The image in view, once claimed; given up when another opens. */
let claimed: string | null = null;
/** The next task, claimed by the server and still loading: it is not in view yet. */
let coming: ImageTask | null = null;
/** The images opened: what was asked for one before is not done to this one. */
const opened = latest();
/** Next tasks asked for: only the last is opened. */
const nexts = latest();
/** How many of them are on their way, and what the server claimed for them: given back at the end, unless it is in view. */
let nextsUnderWay = 0;
const given = new Set<string>();
let rejectCategory: IssueCategory = 'other';

/** A failure in the tray, under what was being done. */
const failed = (title: string) => (error: unknown): void => void notifyError(title, error);

const ORDER_LABEL: Record<QueueOrder, string> = {
    default: 'Next: default order',
    least_confident: 'Next: least confident',
    margin: 'Next: smallest margin',
    no_predictions_above: 'Next: no suggestions above',
};

const QUEUE_ORDERS: readonly QueueOrder[] = ['default', 'least_confident', 'margin', 'no_predictions_above'];
const QUEUES: readonly QueueKind[] = ['annotate', 'review'];
/** The queue a control of the page is for, by its data attribute. */
const queueNamed = (name: string | undefined): QueueKind | null => QUEUES.find((kind) => kind === name) ?? null;

/** The next-task order chosen in the bar, and its confidence threshold. */
function queueOrder(): { order: QueueOrder; threshold: number } {
    const picked = byId<HTMLSelectElement>('queue-order')?.value;
    const threshold = byId<HTMLInputElement>('queue-threshold');
    const raw = Number(threshold?.value ?? 0.5);
    return {
        order: QUEUE_ORDERS.find((order) => order === picked) ?? 'default',
        threshold: Number.isFinite(raw) ? Math.min(1, Math.max(0, raw)) : 0.5,
    };
}

/** Whether the person is reviewing the image in view, rather than annotating it. */
function reviewing(): boolean {
    return task?.can_review === true;
}

/** The stage the image in view is at; null until its claim is answered. */
export const shownStage = (): Stage | null => task?.stage ?? null;

/** Whether approving the image does something again, though it was approved at `stage` and not changed since. */
export function approvableAgain(stage: Stage | null): boolean {
    const now = shownStage();
    return now !== stage && now !== null && (reviewing() || !['submitted', 'in_review', 'done'].includes(now));
}

/** The queue being worked through, or the one the image in view belongs to. */
function currentKind(): QueueKind {
    return queue ?? (reviewing() ? 'review' : 'annotate');
}

/** What the approve button does here: approve under review, submit otherwise. */
export function approveLabel(): string {
    if (!config.workflow) return 'Approve';
    const label = reviewing() ? 'Approve' : 'Submit';
    return queue ? `${label} & next` : label;
}

function showTask(): void {
    const chips: HTMLElement[] = [];
    if (task) {
        chips.push(h('span', { class: 'wf-chip', 'data-stage': task.stage }, STAGE_LABEL[task.stage]));
        const others = task.claims.filter((holder) => holder.user_id !== config.userId);
        if (others.length) {
            chips.push(h('span', { class: 'wf-chip wf-chip--editing' },
                         `${others.map(holderName).join(', ')} ${others.length > 1 ? 'are' : 'is'} editing`));
        }
    }
    if (queue) chips.push(h('span', { class: 'wf-chip wf-chip--queue' }, queue === 'review' ? 'Review queue' : 'My queue'));
    const chosen = queueOrder();
    if (chosen.order !== 'default') {
        chips.push(h('span', { class: 'wf-chip wf-chip--order' }, ORDER_LABEL[chosen.order]));
    }
    requireId('task-chips').replaceChildren(...chips);
    const reject = document.getElementById('reject-popover');
    if (reject) reject.hidden = !reviewing();
    // In your own pass the button submits that pass, and its tab says so.
    if (!showingMine()) requireId('approve-btn').textContent = approveLabel();
}

function track(next: ImageTask): void {
    task = next;
    patchImage(next.image, { stage: next.stage, assignees: next.assignees, claims: next.claims });
    showTask();
}

/** Claim the image in view, or renew the claim, and show where it stands. */
function claimShown(filename: string): void {
    void api.workflow.claim(projectName, filename).then((next) => {
        if (claimed !== filename) return;
        track(next);
        // The list may be older than that.
        if (next.stage === 'rework') showWhySentBack(filename);
    }).catch(async (error: unknown) => {
        // The guide says itself what to do; the image is claimed once it is read.
        if (error instanceof ApiError && error.status === 403 && await isGuideAwaited()) return;
        notifyError('Could not claim the image', error);
    });
}

/** The editor opened an image: claim it, and give up the one before. */
export function openTask(filename: string): void {
    if (!config.workflow) return;
    // Read again: the same image, and still claimed.
    if (claimed === filename && task?.image === filename && !coming) return;
    opened.begin();
    if (claimed && claimed !== filename) release(claimed);
    claimed = filename;
    task = null;
    if (coming?.image === filename) {
        track(coming);
        return;
    }
    showTask();
    claimShown(filename);
}

function release(filename: string): void {
    void api.workflow.release(projectName, filename).catch(() => {});
}

/** The editor closed: give up the image, so the queues and the others see it free. */
export function closeTask(): void {
    opened.begin();
    if (!claimed) return;
    release(claimed);
    claimed = null;
    task = null;
    // The others went on meanwhile.
    refreshQueueCounts();
}

/**
 * Show the queue's images in the grid, then open its next task. The image in
 * view stays the one to skip, reject or submit until the next is shown; when
 * the person opened another one meanwhile, the next task is given back.
 */
async function nextTask(kind: QueueKind = currentKind()): Promise<void> {
    nextsUnderWay += 1;
    try {
        await openNext(kind);
    } finally {
        nextsUnderWay -= 1;
        // Not before: a later one may be given the same image.
        if (!nextsUnderWay) {
            for (const image of given) if (image !== claimed) release(image);
            given.clear();
        }
    }
}

async function openNext(kind: QueueKind): Promise<void> {
    const isLatest = nexts.begin();
    const stayed = opened.watch();
    coming = null;
    const segment = document.querySelector<HTMLButtonElement>(`#status-filter [data-queue="${kind}"]`);
    const next = await api.workflow.next(projectName, kind, queueOrder());
    if (next.image) given.add(next.image.image);
    showQueueCounts(kind, next.queue.remaining);
    if (!isLatest()) return;
    if (!next.image) {
        notify({
            tone: 'info',
            title: next.queue.limit_reached
                ? `You reached the limit of ${next.queue.task_limit} tasks on this project`
                : 'Your queue is empty',
        });
        // The one just done stays in view, at the stage it is at now.
        if (stayed() && claimed) claimShown(claimed);
        return;
    }
    // Read the queue again: the image just done has left it.
    const { image } = next.image;
    try {
        if (stayed() && segment) await chooseSegment(segment);
        const index = stayed() ? await imageIndex(image) : null;
        if (!isLatest()) return;
        if (index !== null && stayed()) {
            queue = kind;
            coming = next.image;
            await showImage(index);
        }
    } finally {
        if (isLatest()) coming = null;
    }
}

/** The image was submitted or accepted, and has left a queue: in one, on to the next. */
export function approved(): void {
    if (!config.workflow) return;
    refreshQueueCounts();
    if (queue) void nextTask().catch(failed('Could not open the next task'));
    else if (claimed) claimShown(claimed);
}

function showQueueCounts(kind: QueueKind, remaining: number): void {
    const count = document.querySelector(`[data-queue-count="${kind}"]`);
    if (!count) return;
    count.textContent = remaining.toLocaleString();
    count.removeAttribute('aria-label');
}

function refreshQueueCounts(): void {
    for (const count of queryAll<HTMLElement>('[data-queue-count]')) {
        const kind = queueNamed(count.dataset.queueCount);
        if (!kind) continue;
        void api.workflow.queue(projectName, kind).then((state) => showQueueCounts(kind, state.remaining))
            .catch(() => {
                count.textContent = '–';
                count.setAttribute('aria-label', 'could not be counted');
            });
    }
}

function initSkip(): void {
    const close = initPopover(requireId('skip-popover'));
    const form = requireId<HTMLFormElement>('skip-form');
    const reason = requireId<HTMLTextAreaElement>('skip-reason');
    reason.required = config.skipComment === true;
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        if (!claimed) return;
        const [kind, filename, sent] = [currentKind(), claimed, reason.value.trim()];
        // The form is free for the next image at once; sent again, it is as it was written.
        const skip = (): void => {
            const stayed = opened.watch();
            void api.workflow.skip(projectName, filename, sent, kind).then((next) => {
                if (!stayed() || claimed !== filename) return undefined;
                track(next);
                claimed = null;
                return nextTask(kind);
            }).catch((error: unknown): void => void notifyError(`Could not skip ${filename}`, error, { retry: skip }));
        };
        reason.value = '';
        close();
        skip();
    });
}

function initReject(): void {
    const close = initPopover(requireId('reject-popover'));
    const mark = categoryPicker(requireId('reject-categories'), (category) => {
        rejectCategory = category;
        mark(category);
    });
    mark(rejectCategory);
    const form = requireId<HTMLFormElement>('reject-form');
    const comment = requireId<HTMLTextAreaElement>('reject-comment');
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        if (!claimed) return;
        const filename = claimed;
        const decision = { decision: 'reject' as const, comment: comment.value.trim(), category: rejectCategory };
        const reject = (): void => {
            const stayed = opened.watch();
            void api.workflow.review(projectName, filename, decision).then((next) => {
                notify({ tone: 'ok', title: `${filename} was sent back for rework` });
                if (!stayed() || claimed !== filename) return;
                track(next);
                // The rejection gave up every claim: the image waits for whoever reworks it.
                claimed = null;
                if (queue) void nextTask().catch(failed('Could not open the next task'));
            }).catch((error: unknown): void => void notifyError(`Could not send ${filename} back`, error, { retry: reject }));
        };
        comment.value = '';
        close();
        reject();
    });
}

function initAssign(): void {
    const close = initPopover(requireId('assign-popover'));
    const people = requireId('assign-people');
    people.replaceChildren(...(config.team ?? []).map((username) => h('button', {
        type: 'button', class: 'vf-chip', 'data-username': username, 'aria-pressed': 'false',
        onclick: ({ currentTarget: chip }: Event) => {
            if (chip instanceof HTMLElement) chip.setAttribute('aria-pressed', String(chip.getAttribute('aria-pressed') !== 'true'));
        },
    }, username)));
    const kinds = queryAll<HTMLButtonElement>('#assign-kind [data-kind]');
    for (const button of kinds) {
        setPicked(button, button.classList.contains('is-active'));
        button.addEventListener('click', () => kinds.forEach((b) => setPicked(b, b === button)));
    }
    const send = (to: string[]) => {
        const images = selectedImageUrls().map((url) => decodeURIComponent(url.split('/').pop() ?? ''));
        const kind = queueNamed(query('#assign-kind .is-active')?.dataset.kind) ?? 'annotate';
        const split = requireId<HTMLInputElement>('assign-split').checked;
        void api.workflow.assign(projectName, images, to, { kind, split }).then((result) => {
            close();
            notify({
                tone: 'ok',
                title: to.length
                    ? `${result.images.toLocaleString()} images assigned`
                    : `${result.images.toLocaleString()} images are back in the pool`,
            });
            refreshQueueCounts();
            return reloadImages();
        }).catch(failed('Could not assign the images'));
    };
    requireId<HTMLFormElement>('assign-form').addEventListener('submit', (event) => {
        event.preventDefault();
        const to = queryAll<HTMLElement>('[aria-pressed="true"]', people).map((chip) => chip.dataset.username ?? '');
        if (to.length) send(to);
    });
    requireId('unassign-btn').addEventListener('click', () => send([]));
}

export function initWorkflow(): void {
    if (!config.workflow) return;
    initSkip();
    if (config.canReview) {
        initReject();
        initAssign();
    }
    requireId('next-task-btn').addEventListener('click', () => void nextTask().catch(failed('Could not open the next task')));
    const orderSelect = byId<HTMLSelectElement>('queue-order');
    const thresholdWrap = document.getElementById('queue-threshold-wrap');
    const syncOrder = (): void => {
        if (thresholdWrap) thresholdWrap.hidden = orderSelect?.value !== 'no_predictions_above';
        showTask();
    };
    orderSelect?.addEventListener('change', syncOrder);
    document.getElementById('queue-threshold')?.addEventListener('change', syncOrder);
    // A filter segment says which queue is being worked through, if any.
    for (const segment of queryAll<HTMLButtonElement>('#status-filter [data-status]')) {
        segment.addEventListener('click', () => {
            queue = queueNamed(segment.dataset.queue);
            showTask();
        });
    }
    // The page was loaded again, or a link opened it, in the middle of a queue.
    queue = filters.queue;
    syncOrder();
    refreshQueueCounts();
    const renew = (): void => {
        if (claimed) claimShown(claimed);
    };
    window.setInterval(renew, HEARTBEAT_MS);
    window.addEventListener('vf:guide-read', renew);
    window.addEventListener('pagehide', () => {
        if (claimed) void api.workflow.release(projectName, claimed, { keepalive: true }).catch(() => {});
    });
}
