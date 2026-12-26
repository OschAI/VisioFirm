/** Tracking runs: started here or before the page was opened, and what they change once they are through. */
import { api } from '../core/api.js';
import { plural } from '../core/dom.js';
import type { TrackRequest } from '../core/types.js';
import { followJob, notify, notifyError, reattachJobs, type JobView } from '../ui/tray.js';
import { videoName } from './loading.js';
import { savedFirst } from './savedFirst.js';
import { reloadAnnotations, saveFrames } from './saving.js';
import { clip, frameNumber, lastIndex } from './state/clip.js';
import { inView } from './state/frames.js';
import { posed, projectName } from './state/page.js';
import { selection } from './state/selection.js';
import { seedOf } from './trackingSeeds.js';
import { inTurn, saidIfLong } from './turns.js';

/** How the tray shows a tracking job; `retry` runs the same request again. */
function trackingView(videoId: number, title: string, retry?: () => void): JobView {
    const name = videoName(videoId);
    return {
        noun: 'Tracking',
        icon: 'fa-route',
        title: () => title,
        meta: [name],
        done: async (job) => {
            // The video in view shows the new proposals before the card says they are there.
            if (clip.id === videoId) {
                await saidIfLong(saveFrames());
                await reloadAnnotations();
            }
            const tracked = job.result?.frames;
            const frames = typeof tracked === 'number' ? tracked : 0;
            const what = posed ? 'poses' : 'boxes';
            // The server's last word, unless it only counted the frames.
            const cut = job.detail?.startsWith('The video ended') ? `${job.detail}. ` : '';
            return {
                title: `Tracked ${plural(frames, 'frame')}`,
                body: `${cut}${name}: dashed ${what} are suggestions until accepted.`,
                tone: cut ? 'warn' : 'ok',
            };
        },
        retry,
    };
}

/** Start a run; the tray follows it, and `failed` is what it says when it cannot begin. */
export async function track(videoId: number, body: TrackRequest, title: string, failed: string): Promise<void> {
    const again = (): void => void track(videoId, body, title, failed);
    try {
        const job = await api.videos.track(projectName, videoId, body);
        void followJob(job, trackingView(videoId, title, again));
    } catch (error) {
        notifyError(failed, error, { retry: again });
    }
}

/** Run Lucas-Kanade optical flow on the selected pose from this keyframe to the end. */
export async function trackSelectedPose(): Promise<void> {
    const { annotation: selected } = selection;
    const videoId = clip.id;
    if (selected?.type !== 'keypoints' || videoId === null) return;
    if (selected.isPreannotation) {
        notify({ tone: 'warn', title: 'Make this frame a keyframe first', body: 'Use Make keyframe, then track the points.' });
        return;
    }
    // The frame it was asked on, whichever is shown once the frame is saved.
    const [first, last] = [frameNumber(inView.index), frameNumber(lastIndex())];
    try {
        if (!(await savedFirst('Points not tracked'))) return;
        const byFrame = await saidIfLong(inTurn(videoId, () => api.videos.annotations(projectName, videoId)));
        const seeds = Object.entries(byFrame).flatMap(([frame, { contents }]) => (
            Number(frame) < first || Number(frame) > last ? [] : contents().filter(({ isPreannotation, label, track_id }) => !isPreannotation && (
                selected.track_id != null ? track_id === selected.track_id : label === selected.label && track_id == null
            )).flatMap((annotation) => seedOf(annotation, Number(frame)) ?? [])));
        if (!seeds.some((seed) => seed.keyframe_frame === first)) {
            notify({ tone: 'warn', title: 'No keyframe here', body: 'Make this frame a keyframe first.' });
            return;
        }
        await track(videoId, { method: 'flow', kind: 'keypoints', start_frame: first, end_frame: last, annotations: seeds },
            `Tracking points ${first}–${last}`, 'Could not track the points');
    } catch (error) {
        notifyError('Could not track the points', error);
    }
}

/** A run started before this page was opened (or reloaded), or by the assistant, is a job on the server. */
export async function followEarlierRuns(): Promise<void> {
    await reattachJobs((job) => {
        const match = job.kind === 'track' ? job.target?.match(/^track:(.+):(\d+)$/) : null;
        return match?.[1] === projectName ? trackingView(Number(match[2]), 'Tracking') : null;
    }).catch((): void => undefined);
}
