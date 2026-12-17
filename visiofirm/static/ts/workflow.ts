import { showingMine } from './annotationTabs.js';
import { api } from './api.js';
import { h, initPopover, query, queryAll, readConfig, requireId, setPicked } from './dom.js';
import { projectName } from './globals.js';
import { STAGE_LABEL, holderName } from './gridColumns.js';
import {
    chooseSegment, imageIndex, patchImage, reloadImages, selectedImageUrls, showImage,
} from './imageBrowser.js';
import { categoryPicker } from './issuePins.js';
import type { AppConfig, ImageTask, IssueCategory, QueueKind, QueueOrder } from './types.js';
import { notify, notifyError } from './ui/tray.js';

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

const config = readConfig<AppConfig>();
let task: ImageTask | null = null;
/** The queue being worked through, picked in the grid or by Next task. */
let queue: QueueKind | null = null;
/** The image last claimed, to give up when another opens. */
let claimed: string | null = null;
let rejectCategory: IssueCategory = 'other';

/** A failure in the tray, under what was being done. */
const failed = (title: string) => (error: unknown): void => void notifyError(title, error);

const ORDER_LABEL: Record<QueueOrder, string> = {
    default: 'Next: default order',
    least_confident: 'Next: least confident',
    margin: 'Next: smallest margin',
    no_predictions_above: 'Next: no predictions above',
};

/** The next-task order chosen in the bar, and its confidence threshold. */
function queueOrder(): { order: QueueOrder; threshold: number } {
    const select = document.getElementById('queue-order') as HTMLSelectElement | null;
    const threshold = document.getElementById('queue-threshold') as HTMLInputElement | null;
    const raw = Number(threshold?.value ?? 0.5);
    return {
        order: (select?.value ?? 'default') as QueueOrder,
        threshold: Number.isFinite(raw) ? Math.min(1, Math.max(0, raw)) : 0.5,
    };
}

/** Whether the person is reviewing the image in view, rather than annotating it. */
function reviewing(): boolean {
    return task?.can_review === true;
}

/** The queue being worked through, or the one the image in view belongs to. */
function currentKind(): QueueKind {
    return queue ?? (reviewing() ? 'review' : 'annotate');
}

/** What the approve button does here: accept under review, submit otherwise. */
export function approveLabel(): string {
    if (!config.workflow) return 'Approve';
    const label = reviewing() ? 'Accept' : 'Submit';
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
        if (claimed === filename) track(next);
    }).catch(failed('Could not claim the image'));
}

/** The editor opened an image: claim it, and give up the one before. */
export function openTask(filename: string): void {
    if (!config.workflow) return;
    // Next task claimed it already.
    if (claimed === filename && task?.image === filename) return;
    if (claimed && claimed !== filename) void api.workflow.release(projectName, claimed).catch(() => {});
    claimed = filename;
    task = null;
    showTask();
    claimShown(filename);
}

/** The editor closed: give up the image, so the queues and the others see it free. */
export function closeTask(): void {
    if (!claimed) return;
    void api.workflow.release(projectName, claimed).catch(() => {});
    claimed = null;
    task = null;
}

/** Show the queue's images in the grid, then open its next task. */
async function nextTask(kind: QueueKind = currentKind()): Promise<void> {
    const segment = document.querySelector<HTMLButtonElement>(`#status-filter [data-queue="${kind}"]`);
    const next = await api.workflow.next(projectName, kind, queueOrder());
    showQueueCounts(kind, next.queue.remaining);
    if (!next.image) {
        notify({
            tone: 'info',
            title: next.queue.limit_reached
                ? `You reached the limit of ${next.queue.task_limit} tasks on this project`
                : 'Your queue is empty',
        });
        return;
    }
    // Read the queue again: the image just done has left it.
    if (segment) await chooseSegment(segment);
    queue = kind;
    if (claimed && claimed !== next.image.image) void api.workflow.release(projectName, claimed).catch(() => {});
    claimed = next.image.image;
    track(next.image);
    const index = await imageIndex(next.image.image);
    if (index !== null) await showImage(index);
}

/** The image was submitted or accepted: in a queue, on to the next. */
export function approved(): void {
    if (!config.workflow) return;
    if (queue) void nextTask().catch(failed('Could not open the next task'));
    else if (claimed) claimShown(claimed);
}

function showQueueCounts(kind: QueueKind, remaining: number): void {
    const count = document.querySelector(`[data-queue-count="${kind}"]`);
    if (count) count.textContent = remaining.toLocaleString();
}

function refreshQueueCounts(): void {
    for (const count of queryAll<HTMLElement>('[data-queue-count]')) {
        const kind = count.dataset.queueCount as QueueKind;
        void api.workflow.queue(projectName, kind).then((state) => showQueueCounts(kind, state.remaining))
            .catch(() => {});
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
        const kind = currentKind();
        void api.workflow.skip(projectName, claimed, reason.value.trim(), kind).then((next) => {
            reason.value = '';
            close();
            track(next);
            claimed = null;
            return nextTask(kind);
        }).catch(failed('Could not skip the image'));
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
        void api.workflow.review(projectName, filename, {
            decision: 'reject', comment: comment.value.trim(), category: rejectCategory,
        }).then((next) => {
            comment.value = '';
            close();
            track(next);
            notify({ tone: 'ok', title: 'Sent back for rework' });
            // The rejection gave up every claim: the image waits for whoever reworks it.
            claimed = null;
            if (queue) void nextTask().catch(failed('Could not open the next task'));
        }).catch(failed('Could not send the image back'));
    });
}

function initAssign(): void {
    const close = initPopover(requireId('assign-popover'));
    const people = requireId('assign-people');
    people.replaceChildren(...(config.team ?? []).map((username) => h('button', {
        type: 'button', class: 'vf-chip', 'data-username': username, 'aria-pressed': 'false',
        onclick: (event: Event) => {
            const chip = event.currentTarget as HTMLElement;
            chip.setAttribute('aria-pressed', String(chip.getAttribute('aria-pressed') !== 'true'));
        },
    }, username)));
    const kinds = queryAll<HTMLButtonElement>('#assign-kind [data-kind]');
    for (const button of kinds) {
        setPicked(button, button.classList.contains('is-active'));
        button.addEventListener('click', () => kinds.forEach((b) => setPicked(b, b === button)));
    }
    const send = (to: string[]) => {
        const images = selectedImageUrls().map((url) => decodeURIComponent(url.split('/').pop() ?? ''));
        const kind = (query<HTMLElement>('#assign-kind .is-active').dataset.kind ?? 'annotate') as QueueKind;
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
    const orderSelect = document.getElementById('queue-order') as HTMLSelectElement | null;
    const thresholdWrap = document.getElementById('queue-threshold-wrap');
    const syncOrder = (): void => {
        if (thresholdWrap) thresholdWrap.hidden = orderSelect?.value !== 'no_predictions_above';
        showTask();
    };
    orderSelect?.addEventListener('change', syncOrder);
    document.getElementById('queue-threshold')?.addEventListener('change', syncOrder);
    syncOrder();
    // A filter segment says which queue is being worked through, if any.
    for (const segment of queryAll<HTMLButtonElement>('#status-filter [data-status]')) {
        segment.addEventListener('click', () => {
            queue = (segment.dataset.queue as QueueKind | undefined) ?? null;
            showTask();
        });
    }
    refreshQueueCounts();
    window.setInterval(() => {
        if (claimed) claimShown(claimed);
    }, HEARTBEAT_MS);
    window.addEventListener('pagehide', () => {
        if (claimed) void api.workflow.release(projectName, claimed, { keepalive: true }).catch(() => {});
    });
}
