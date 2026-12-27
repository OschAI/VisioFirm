/** The video element, out of sight, and the picture the canvas shows: a copy of the last frame it decoded. */
import { contextOf } from '../core/canvas.js';
import { clip } from './state/clip.js';
import { inView } from './state/frames.js';
import { requestDraw } from './state/redraw.js';
import { setPicture, stage } from './state/view.js';

export const video = document.createElement('video');
// In the page, not detached: a video that is never composited presents no
// frames, and requestVideoFrameCallback would never fire.
video.className = 'vv-source';
video.muted = true;
video.playsInline = true;
video.preload = 'auto';
stage.append(video);

export const isFirefox = CSS.supports('-moz-appearance', 'none');

/** Not the video itself is drawn: while a seek decodes, it draws nothing, and the canvas would flash blank between frames. */
const buffer = document.createElement('canvas');
const bufferCtx = contextOf(buffer);
export const picture: HTMLCanvasElement = buffer;

const NONE = -1;
let index = NONE;

/** The frame whose picture is on the canvas: while another one decodes, not the shown one yet. */
export const picturedIndex = (): number => index;
export const isPictured = (): boolean => index === inView.index;

/** The picture there is of no frame of the video that is loading. */
export function forgetPicture(): void {
    index = NONE;
    requestDraw();
}

/** A picture of the video, and the frame it is of. */
export interface Picture {
    image: ImageBitmap | VideoFrame | HTMLVideoElement;
    index: number;
}

/** One that is not shown, or not any more: a large one holds its memory until then. */
export function letGoOf({ image }: Picture): void {
    if (!(image instanceof HTMLVideoElement)) image.close();
}

/** Show a picture from now on, in the size the server knows the video by: a browser stretches one whose pixels are not square. */
export function keepPicture(picture: Picture): void {
    const { width, height } = clip;
    if (buffer.width !== width || buffer.height !== height) {
        buffer.width = width;
        buffer.height = height;
        setPicture(width, height);
    }
    bufferCtx.drawImage(picture.image, 0, 0, width, height);
    letGoOf(picture);
    index = picture.index;
    requestDraw();
    cancelAnimationFrame(again);
    if (isFirefox && picture.image instanceof HTMLVideoElement) copyAgain(REFRESHES);
}

/** Firefox tells of a picture up to so many screen refreshes before the video has it. */
const REFRESHES = 3;
let again = 0;

/** Copy what the video shows at the next refreshes too: by then it is the picture that was told. */
function copyAgain(left: number): void {
    again = requestAnimationFrame(() => {
        // That is told a moment later.
        if (video.seeking) return;
        bufferCtx.drawImage(video, 0, 0, buffer.width, buffer.height);
        requestDraw();
        if (left > 1) copyAgain(left - 1);
    });
}

// From then on it has another one, or none.
video.addEventListener('seeking', () => cancelAnimationFrame(again));

/** Where the pictures of a video come from: the browser, or the server. */
export interface Source {
    /**
     * That of a frame; null when the browser shows another one instead. `near` allows one of a frame close
     * to it that is here sooner. Fails with {@link CannotShow} when there is none; once `signal` is aborted nothing comes.
     */
    pictureOf(index: number, near: boolean, signal: AbortSignal): Promise<Picture | null>;
    /** Give those of a frame and all after it, each when it is its turn, until none is left: true; or until the video is halted. */
    play(from: number, show: (picture: Picture) => void, signal: AbortSignal): Promise<boolean>;
}

/** There is no such picture, rather than that it did not arrive. */
export class CannotShow extends Error {}

/** Playing always comes to other frames than those to be played: the server has them. */
export class PlaysOthers extends Error {}
