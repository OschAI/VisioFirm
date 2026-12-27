/**
 * The pictures of the open video as the browser decodes them. It is asked which one it shows: before a keyframe
 * of HEVC Chromium shows that of the keyframe, and of some H.264 files it never gets to some frames.
 */
import { send } from '../core/http.js';
import { cameBack } from '../core/session.js';
import { CannotShow, isFirefox, PlaysOthers, video, type Picture, type Source } from './picture.js';
import { beginningAt, isPictureOf, middleOf } from './state/clip.js';
import { playedAfter } from './state/range.js';

/** How long the first picture may take once the video is loaded, while the page is looked at: in the background none is presented. */
const FIRST_PICTURE_MS = 2000;
/** How long after a jump its picture may take to be presented. */
const PRESENTED_MS = 250;
/** How long a jump may take, or loading again after an error. */
const JUMP_MS = 4000;
/** Going to where it is already, a browser presents nothing: then it goes this far beside, in seconds. It tells rounded where that is. */
const BESIDE = 0.001;
const isAt = (time: number): boolean => Math.abs(video.currentTime - time) < BESIDE / 2;
/** How often playing goes to a frame before others are taken to be shown there each time. */
const TRIES = 5;
/** Chromium has it not: there each jump lands on its frame. Firefox shows a frame beside the one it tells after such a jump. */
const canLandNear = typeof video.fastSeek === 'function' && !isFirefox;
/** Chromium alone says when the picture in hand begins: Safari always says 0, and Firefox says seconds as microseconds. */
const tellsTimeInHand = typeof video.fastSeek !== 'function';

const inMs = (ms: number): Promise<null> => new Promise((resolve) => { window.setTimeout(resolve, ms, null); });

/** Wait for an event of the video; an error of it fails, as {@link CannotShow} when its pictures cannot be decoded. */
function until(event: string, signal: AbortSignal): Promise<void> {
    const heard = new AbortController();
    const options = { signal: AbortSignal.any([signal, heard.signal]) };
    return new Promise<void>((resolve, reject) => {
        video.addEventListener(event, () => resolve(), options);
        video.addEventListener('error', () => {
            const why = video.error?.message || 'the browser cannot play it';
            reject(video.error?.code === MediaError.MEDIA_ERR_DECODE ? new CannotShow(why) : new Error(why));
        }, options);
    }).finally(() => heard.abort());
}

/** Hear of each picture that is presented after now, by its time in the file, and when that was. */
function onPresented(heard: (seconds: number, at: number) => void, signal: AbortSignal): void {
    const since = performance.now();
    const next = (_now: number, { mediaTime, presentationTime }: VideoFrameCallbackMetadata): void => {
        if (signal.aborted) return;
        video.requestVideoFrameCallback(next);
        // One from before is told late.
        if (presentationTime >= since) heard(mediaTime, presentationTime);
    };
    video.requestVideoFrameCallback(next);
}

/** Once the page was looked at for so long. */
async function lookedAt(ms: number, signal: AbortSignal): Promise<void> {
    do {
        if (document.hidden) await new Promise((resolve) => { document.addEventListener('visibilitychange', resolve, { once: true, signal }); });
        await inMs(ms);
    } while (document.hidden);
}

/**
 * When the first picture is presented. Not always zero: an H.264 stream with
 * B-frames commonly starts a frame or two in, and every frame number would
 * otherwise be off by that much.
 */
async function timeOf(first: Promise<number>, signal: AbortSignal): Promise<number> {
    const begin = await Promise.race([first, lookedAt(FIRST_PICTURE_MS, signal)]);
    if (begin === undefined) throw new CannotShow('the browser shows no picture of it');
    return begin;
}

const isLoaded = (seconds: number): boolean =>
    Array.from({ length: video.buffered.length }, (_, i) => i).some((i) => video.buffered.start(i) <= seconds && seconds < video.buffered.end(i));

/** An error ends the element, for all of its frames: it is loaded again. Gone to before its data is here, Chrome shows nothing any more. */
async function revive(signal: AbortSignal): Promise<void> {
    if (!video.error) return;
    const loaded = until('loadeddata', signal).then(() => true);
    video.load();
    if (!await Promise.race([loaded, inMs(JUMP_MS)])) throw new CannotShow('the browser does not get over an error');
}

/** The picture that the video has now, with its time; null where it has none, or the browser does not tell. */
function inHand(): VideoFrame | null {
    if (!tellsTimeInHand) return null;
    try {
        return new VideoFrame(video);
    } catch {
        return null;
    }
}

const timeIn = ({ timestamp }: VideoFrame): number => timestamp / 1e6;

/** Whether the video is known to have the picture of a frame, a screen refresh before it is told as presented. No is not known: that is told. */
function hasAlready(index: number, begin: number): boolean {
    const frame = inHand();
    frame?.close();
    return frame !== null && isPictureOf(index, timeIn(frame) - begin);
}

class BrowserPictures implements Source {
    /** `begin` is when the first picture is presented; it fails when there is none. */
    constructor(private readonly begin: Promise<number>) {
        // Said when a picture is asked for.
        begin.catch(() => undefined);
    }

    async pictureOf(index: number, near: boolean, signal: AbortSignal): Promise<Picture | null> {
        const begin = await this.begin;
        await revive(signal);
        if (signal.aborted) return null;
        const over = new AbortController();
        const isNear = near && canLandNear;
        const presented = new Promise<number>((resolve) => {
            onPresented((seconds) => {
                if (isNear) resolve(beginningAt(seconds - begin));
                else if (isPictureOf(index, seconds - begin)) resolve(index);
            }, AbortSignal.any([signal, over.signal]));
        });
        try {
            const time = begin + middleOf(index);
            const hasLanded = await Promise.race([this.jump(time, isNear, signal).then(() => true), inMs(JUMP_MS)]);
            // Else the network is slow.
            if (!hasLanded && isLoaded(time)) throw new CannotShow('the browser does not get there');
            if (hasLanded && !video.seeking && hasAlready(index, begin)) return { image: video, index };
            const shown = hasLanded && await Promise.race([presented, inMs(PRESENTED_MS)]);
            return typeof shown === 'number' && !video.seeking ? { image: video, index: shown } : null;
        } finally {
            over.abort();
        }
    }

    private jump(time: number, isNear: boolean, signal: AbortSignal): Promise<void> {
        const landed = until('seeked', signal);
        if (isNear) video.fastSeek(time);
        else video.currentTime = isAt(time) ? time + BESIDE : time;
        return landed;
    }

    async play(from: number, show: (picture: Picture) => void, signal: AbortSignal): Promise<boolean> {
        const begin = await this.begin;
        await revive(signal);
        if (signal.aborted) return false;
        const over = new AbortController();
        const ended = AbortSignal.any([signal, over.signal]);
        ended.addEventListener('abort', () => video.pause());
        try {
            const others = this.showEach(begin, show, ended);
            if (!isAt(begin + middleOf(from)) && !isAt(begin + middleOf(from) + BESIDE)) video.currentTime = begin + middleOf(from);
            await Promise.race([others, Promise.all([halted(ended), video.play()])]);
            return video.ended;
        } finally {
            over.abort();
        }
    }

    /** Show each frame that is to be played as it is presented, and go to the next where that is another. Fails when it never gets there. */
    private showEach(begin: number, show: (picture: Picture) => void, signal: AbortSignal): Promise<never> {
        return new Promise((_, reject) => {
            /** The frame presented last; none since the jump that began at `since`. */
            let [index, since]: [number | null, number] = [null, 0];
            let tries = 0;
            const present = (): void => {
                if (index === null || video.seeking || video.paused) return;
                // A busy page hears of a picture when the video may show the next one: what is shown is the one it has.
                const frame = inHand();
                if (frame) index = beginningAt(timeIn(frame) - begin);
                const next = playedAfter(index - 1);
                if (next === index) {
                    tries = 0;
                    show({ image: frame ?? video, index });
                    return;
                }
                frame?.close();
                if (next !== null && ++tries > TRIES) reject(new PlaysOthers());
                else if (next !== null) video.currentTime = begin + middleOf(next);
            };
            video.addEventListener('seeking', () => { [index, since] = [null, performance.now()]; }, { signal });
            // One can be presented before the jump to it is over, and is had only then.
            video.addEventListener('seeked', present, { signal });
            onPresented((seconds, at) => {
                if (at < since) return;
                index = beginningAt(seconds - begin);
                present();
            }, signal);
        });
    }
}

/** Once it plays no more. */
async function halted(signal: AbortSignal): Promise<void> {
    // That it was halted before is told late.
    do await until('pause', signal); while (!video.paused);
}

const load = async (url: string, signal: AbortSignal): Promise<void> => {
    const loaded = until('loadeddata', signal);
    video.src = url;
    await loaded;
};

const isServed = (url: string): Promise<boolean> =>
    send('GET', url, { root: '', headers: { Range: 'bytes=0-0' } }).then(() => true, () => false);

/** Load a video. Fails with {@link CannotShow} when the browser shows no pictures of it, and otherwise when its file does not come. */
export async function openInBrowser(url: string, signal: AbortSignal): Promise<Source> {
    if (typeof video.requestVideoFrameCallback !== 'function') throw new CannotShow('the browser does not say which picture of it is shown');
    const first = new Promise<number>((resolve) => onPresented(resolve, signal));
    await load(url, signal).catch(async (error: unknown) => {
        // The session had ended, or one request failed; for a file that it cannot play a browser says the same.
        if (error instanceof CannotShow || !(await cameBack() || await isServed(url)) || signal.aborted) throw error;
        await load(url, signal).catch((again: unknown) => { throw new CannotShow(again instanceof Error ? again.message : ''); });
    });
    // It plays the sound of one whose pictures it cannot decode.
    if (!video.videoWidth) throw new CannotShow('the browser cannot show its pictures; convert it to H.264, VP9 or AV1');
    return new BrowserPictures(timeOf(first, signal));
}

/** Let go of the video. */
export function closeInBrowser(): void {
    video.removeAttribute('src');
    video.load();
}
