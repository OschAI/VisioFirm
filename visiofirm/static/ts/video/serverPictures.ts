/** The server's pictures of the open video, those that are tracked and exported, where the browser shows another or none. */
import { api } from '../core/api.js';
import { ApiError } from '../core/errorReporter.js';
import { CannotShow, letGoOf, picturedIndex, video, type Picture, type Source } from './picture.js';
import { clip, frameNumber, secondsOf } from './state/clip.js';
import { projectName } from './state/page.js';
import { playedAfter } from './state/range.js';
import { pictureCame, waitForPicture } from './waiting.js';

async function pictureOf(index: number, _near?: boolean, signal?: AbortSignal): Promise<Picture> {
    try {
        return { image: await createImageBitmap(await api.videos.picture(projectName, clip.id ?? 0, frameNumber(index), signal)), index };
    } catch (error) {
        throw error instanceof ApiError && error.status === 400 ? new CannotShow(error.message) : error;
    }
}

/** How long a frame is seen, in ms; where playing begins again as long as any. */
const shownFor = (index: number, next: number): number =>
    (next > index ? secondsOf(next) - secondsOf(index) : 1 / clip.fps) * 1000 / video.playbackRate;

/** Say so when it takes long. */
async function waitFor(coming: Promise<Picture>): Promise<Picture> {
    waitForPicture();
    const picture = await coming;
    pictureCame();
    return picture;
}

/** Each frame for its time, or until the next one is here. */
async function play(from: number, show: (picture: Picture) => void, signal: AbortSignal): Promise<boolean> {
    let [at, since] = [from, -Infinity];
    for (let next: number | null = from; next !== null; next = playedAfter(at)) {
        const picture = next === picturedIndex() ? null : await waitFor(pictureOf(next, false, signal));
        // On time, or as soon as it is here.
        since = Math.max(since + shownFor(at, next), performance.now());
        await new Promise((resolve) => { window.setTimeout(resolve, since - performance.now()); });
        if (signal.aborted) {
            if (picture) letGoOf(picture);
            return false;
        }
        if (picture) show(picture);
        at = next;
    }
    return true;
}

export const serverPictures: Source = { pictureOf, play };

/** Fails when the server has none of these frames: with what kept them from arriving, or with `refusal`. */
export async function requireOneOf(indexes: number[], refusal: Error): Promise<void> {
    const answers = await Promise.allSettled(indexes.map((index) => pictureOf(index)));
    for (const answer of answers) if (answer.status === 'fulfilled') letGoOf(answer.value);
    const reasons = answers.flatMap((answer) => (answer.status === 'rejected' ? [answer.reason as unknown] : []));
    if (reasons.length === indexes.length) throw reasons.find((reason) => !(reason instanceof CannotShow)) ?? refusal;
}
