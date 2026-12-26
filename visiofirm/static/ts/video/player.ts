/**
 * Which frame is shown: going to one, playing, and the picture and the
 * annotations belonging together through both. The pictures come from the
 * browser, or from the server where the browser has not the right ones.
 */
import { cameBack } from '../core/session.js';
import { notify, notifyError } from '../ui/tray.js';
import { closeInBrowser, openInBrowser } from './browserPictures.js';
import { letGo } from './letGo.js';
import { CannotShow, forgetPicture, isPictured, keepPicture, letGoOf, PlaysOthers, type Picture, type Source } from './picture.js';
import { requireOneOf, serverPictures } from './serverPictures.js';
import { clip, frameNumber, lastIndex } from './state/clip.js';
import { inView, showFrame } from './state/frames.js';
import { select } from './state/selection.js';
import { pictureCame, pictureFailed, waitForPicture } from './waiting.js';

/** A frame gone to, whose picture is asked for. */
interface Asked {
    index: number;
    /** One of a frame close to it will do for now. */
    near: boolean;
    /** The browser had not the right one. */
    atServer: boolean;
    /** Ends the asking. */
    over: AbortController;
}

/** All that is known of the open video; another one begins anew. */
interface Opened {
    source: Source;
    /** Why it is not the browser; null while that is. */
    refusal: Error | null;
    /** The server's pictures are shown from now on, and that is said. */
    isLeft: boolean;
    /** What the browser failed with at the frame asked for last: if the server has that, or the next one, the browser is left. */
    failedWith: Error | null;
    /** What is asked for, and what was asked for meanwhile: only the latest is kept. */
    asked: Asked | null;
    next: Asked | null;
    /** While it plays: ends that. */
    playing: AbortController | null;
    /** Set while playing on past frames that cannot be shown: the last one that was, and how far the next try goes. */
    passing: { from: number; step: number } | null;
    /** Aborted once another video is opened. */
    closed: AbortController;
}

const newlyOpened = (): Opened => ({
    source: serverPictures, refusal: null, isLeft: false, failedWith: null, asked: null, next: null, playing: null, passing: null, closed: new AbortController(),
});
let opened = newlyOpened();

type Listener = () => void;
const heard: { frame: Listener[]; playing: Listener[] } = { frame: [], playing: [] };
/** Hear of another frame being shown. */
export const onFrame = (listener: Listener): void => void heard.frame.push(listener);
/** Hear of playing being begun or ended. */
export const onPlaying = (listener: Listener): void => void heard.playing.push(listener);
const tellPlaying = (): void => heard.playing.forEach((listener) => listener());

/** Make the frame at `index` the one being edited and shown in the controls. */
function show(index: number): void {
    if (index === inView.index) return;
    letGo('frame');
    showFrame(index);
    select(null);
    for (const listener of heard.frame) listener();
}

/** From now on the server's pictures are shown: what the browser gave, or is about to, may be another frame's. */
function leaveBrowser(own: Opened, refusal: Error): void {
    if (own.isLeft) return;
    own.isLeft = true;
    own.source = serverPictures;
    own.refusal = refusal;
    if (!own.asked?.atServer) dropAsked(own);
    halt(own);
    forgetPicture();
    closeInBrowser();
    notify({
        tone: 'warn', title: `This browser cannot show all of ${clip.name}`,
        body: 'The server sends its pictures one by one instead: going through the frames takes longer. All else works as usual.',
    });
}

/** The picture of a frame: the server's where the browser shows another. None when it is not wanted any more. */
async function pictureOf(own: Opened, to: Asked): Promise<Picture | null> {
    const { index, near, over: { signal } } = to;
    if (!own.refusal && !own.failedWith) {
        try {
            const picture = await own.source.pictureOf(index, near, signal);
            if (picture) return picture;
        } catch (error) {
            if (!(error instanceof CannotShow)) throw error;
            // One that was dropped is not gone on with, and so never ends.
            if (!signal.aborted) own.failedWith = error;
        }
        if (own.next || signal.aborted) return null;
    }
    to.atServer = !own.refusal;
    const { failedWith } = own;
    own.failedWith = null;
    const picture = await serverPictures.pictureOf(index, near, signal);
    // It is in the file, and the browser fails at it: so it would at others.
    if (failedWith && !signal.aborted) leaveBrowser(own, failedWith);
    return picture;
}

/**
 * Ask for the picture of a frame. One at a time, so a drag across the timeline shows frames as fast as they
 * come instead of beginning anew on every move. Here alone is decided whether one that comes is shown.
 */
async function ask(own: Opened, to: Asked): Promise<void> {
    if (own.asked && !own.asked.atServer) {
        own.next = to;
        return;
    }
    own.asked?.over.abort();
    own.asked = to;
    let picture: Picture | null = null;
    let failure: unknown = null;
    try {
        picture = await pictureOf(own, to);
    } catch (error) {
        failure = error;
    }
    if (to.over.signal.aborted) {
        if (picture) letGoOf(picture);
        return;
    }
    to.over.abort();
    const { next } = own;
    own.asked = own.next = null;
    // One of a frame passed by is better than an older one, but not than that of the frame in hand.
    if (picture) (picture.index === inView.index || !isPictured() ? keepPicture : letGoOf)(picture);
    if (next) void ask(own, next);
    else if (picture) arrived(own);
    else missed(own, failure);
}

/** Nothing that was asked for is wanted any more. */
function dropAsked(own: Opened): void {
    own.asked?.over.abort();
    own.asked = own.next = null;
}

/** The frame in hand has its picture. */
function arrived(own: Opened): void {
    pictureCame();
    if (!own.passing) return;
    const { from } = own.passing;
    own.passing = null;
    if (inView.index > from + 1) {
        notify({ tone: 'warn', title: `Playing went on from frame ${frameNumber(inView.index)}`, body: 'The video is damaged before it: frames there cannot be shown.' });
    }
    void playFrom(own, inView.index);
}

/** It gets none. */
function missed(own: Opened, failure: unknown): void {
    const isDamaged = failure instanceof CannotShow;
    if (own.passing && isDamaged) {
        passOver(own);
        return;
    }
    if (own.passing) {
        own.passing = null;
        tellPlaying();
    }
    // One that is seen was only to be shown again.
    if (isPictured()) {
        pictureCame();
        return;
    }
    const again = (): void => { if (own === opened) seek(inView.index); };
    pictureFailed(isDamaged, again);
    if (!isDamaged) void cameBack().then((back) => { if (back) again(); });
}

/**
 * Go to a frame. The server says when its picture is shown, for videos of any
 * rate, and reads the same one there. The canvas keeps the previous frame, with its own
 * annotations, until the new one is here. `near` asks for less, while more are to come.
 */
export function seek(index: number, near = false): void {
    if (!clip.frames.length) return;
    if (opened.passing) {
        opened.passing = null;
        tellPlaying();
    }
    goTo(opened, index, near);
}

function goTo(own: Opened, index: number, near = false): void {
    const target = Math.max(0, Math.min(lastIndex(), index));
    show(target);
    // Back on the frame that is still seen, there is nothing to wait for.
    if (isPictured()) pictureCame();
    else waitForPicture();
    if (own.playing) void playFrom(own, target);
    else void ask(own, { index: target, near, atServer: false, over: new AbortController() });
}

/** Playing, or about to play on past frames that cannot be shown. */
export const isPlaying = (): boolean => opened.playing !== null || opened.passing !== null;

export function play(): void {
    if (!clip.frames.length) return;
    // From its last frame there is nothing to play but all of it.
    if (inView.index === lastIndex()) show(0);
    if (!isPictured()) waitForPicture();
    void playFrom(opened, inView.index);
}

async function playFrom(own: Opened, from: number): Promise<void> {
    dropAsked(own);
    own.playing?.abort();
    const playing = own.playing = new AbortController();
    tellPlaying();
    const shown = (picture: Picture): void => {
        show(picture.index);
        keepPicture(picture);
        pictureCame();
    };
    let isOver = false;
    let failure: unknown = null;
    try {
        isOver = await own.source.play(from, shown, playing.signal).catch((error: unknown) => {
            if (error instanceof PlaysOthers) return serverPictures.play(inView.index, shown, playing.signal);
            throw error;
        });
    } catch (error) {
        failure = error;
    }
    if (playing.signal.aborted) return;
    own.playing = null;
    if (failure instanceof CannotShow) {
        passOver(own);
        return;
    }
    tellPlaying();
    if (failure) notifyError('Could not play on', failure);
    // The last one need not have been presented: at double speed only every other is.
    goTo(own, isOver ? lastIndex() : inView.index);
}

/** Stop on a whole frame, so the boxes shown are the ones for the picture shown. */
export function pause(): void {
    if (!isPlaying()) return;
    halt(opened);
    seek(inView.index);
}

function halt(own: Opened): void {
    if (!own.playing) return;
    own.playing.abort();
    own.playing = null;
    tellPlaying();
}

/** Try the next frame after one that has no picture, twice as far on each time: a hole ends at a keyframe, which may be hundreds of frames on. */
function passOver(own: Opened): void {
    const { from, step } = own.passing ? { from: own.passing.from, step: own.passing.step * 2 } : { from: inView.index, step: 1 };
    if (inView.index < lastIndex()) {
        own.passing = { from, step };
        goTo(own, inView.index + step);
        return;
    }
    seek(from);
    tellPlaying();
    notify({ tone: 'warn', title: `The video cannot be played on from frame ${frameNumber(from)}`, body: 'It is damaged from there to its end.' });
}

/** Load a video. Never through when another one is loaded meanwhile. */
export async function loadSource(url: string): Promise<void> {
    dropAsked(opened);
    opened.playing?.abort();
    opened.closed.abort();
    const own = opened = newlyOpened();
    forgetPicture();
    try {
        own.source = await openInBrowser(url, own.closed.signal);
    } catch (error) {
        if (!(error instanceof CannotShow)) throw error;
        own.refusal = error;
    }
}

/** Once the frames of the video are here: fails when neither the browser nor the server shows the one at `at`, nor the last. */
export async function requirePictures(at: number): Promise<void> {
    const own = opened;
    // The browser would count its frames from the first that is whole.
    const refusal = own.refusal ?? (clip.frames[0]?.beginning_is_damaged ? new CannotShow('its beginning is damaged') : null);
    if (!refusal || own.isLeft) return;
    await requireOneOf([at, lastIndex()], refusal);
    if (own === opened) leaveBrowser(own, refusal);
}
