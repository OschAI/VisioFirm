/** A pre-annotation run: started, followed in the activity tray, and what may be done with its proposals. */
import { api } from '../../core/api.js';
import { plural } from '../../core/dom.js';
import type { JobStatus } from '../../core/types.js';
import { followJob, notifyError, type JobView } from '../../ui/tray.js';
import { projectName } from '../state/page.js';

export type StartRequest = Record<string, string | number | string[] | null | undefined>;

/** One of the counts a finished run reports: `processed`, `skipped` or `predictions`. */
function countOf(result: JobStatus['result'], name: string): number | undefined {
    const count = result?.[name];
    return typeof count === 'number' ? count : undefined;
}

/** How many images a run skipped, the first of them by name, and the most frequent reasons. */
function skippedText(result: JobStatus['result'], skipped: number | undefined): string {
    if (!skipped) return '';
    const listed = result?.skipped_images;
    const names = Array.isArray(listed) ? listed.slice(0, 3).join(', ') : '';
    const reasons = Object.keys(result?.skipped_reasons ?? {});
    return `${plural(skipped, 'image')} skipped${names ? `: ${names}${skipped > 3 ? ', …' : ''}` : ''}`
        + (reasons.length ? `. ${reasons.slice(0, 2).join('. ')}${reasons.length > 2 ? '. …' : ''}` : '');
}

/** What the page does with a run's proposals: show them in the grid, re-read the images. */
export interface ProposalsPage {
    review: () => void;
    refresh: () => void;
}

/**
 * How the tray shows a pre-annotation job: one started here, or one found
 * running when the page loads. `start` starts another run, for Retry and
 * Resume on CPU; a run found running has no request to repeat.
 */
export function preannotationView(page: ProposalsPage, start: ((request: StartRequest) => void) | null,
                                  request: StartRequest | null, model: string | null): JobView {
    const again = (changes: StartRequest): (() => void) | undefined =>
        start && request ? () => start({ ...request, ...changes }) : undefined;
    return {
        noun: 'Pre-annotation',
        icon: 'fa-wand-magic-sparkles',
        title: () => (model ? `Pre-annotating with ${model}` : 'Pre-annotating'),
        done: (job) => {
            // The grid's statuses change at once, without a click.
            page.refresh();
            const [processed, skipped, predictions] = ['processed', 'skipped', 'predictions'].map((name) => countOf(job.result, name));
            const facts = [model ? `With ${model}` : '', skippedText(job.result, skipped)]
                .filter(Boolean).join(' · ');
            return {
                title: predictions !== undefined
                    ? `Added ${plural(predictions, 'suggestion')} on ${plural(processed ?? 0, 'image')}`
                    : 'Pre-annotation finished',
                body: processed === 0 && !skipped
                    ? 'Every image already has annotations or suggestions.' : facts,
                tone: skipped ? 'warn' : 'ok',
                actions: predictions ? [{ label: 'Review suggestions', primary: true, run: page.review }] : [],
            };
        },
        // Images done keep their proposals: another run does the rest.
        failed: (job) => {
            const resume = again({ device: 'cpu' });
            return job.error_code === 'cuda_oom' && resume
                ? [{ label: 'Resume on CPU', primary: true, run: resume }] : [];
        },
        retry: again({}),
    };
}

/** Start a run and follow it; `model` is what the tray calls it by. */
export async function startRun(page: ProposalsPage, request: StartRequest, model: string): Promise<void> {
    try {
        const job = await api.predictions.start(projectName, request);
        void followJob(job, preannotationView(page, (next) => void startRun(page, next, model), request, model));
    } catch (error) {
        notifyError('Could not start pre-annotation', error, { retry: () => void startRun(page, request, model) });
    }
}
