/** Saying that a frame's picture is still on its way, over a slow network or from a video that decodes slowly, or that it cannot be shown. */
import { h } from '../core/dom.js';
import { isPictured, video } from './picture.js';
import { frameNumber } from './state/clip.js';
import { inView } from './state/frames.js';
import { stage } from './state/view.js';

/** A picture that takes no longer than this is not worth a word. */
const PATIENCE_MS = 400;

const text = h('span');
const retry = h('button', { type: 'button', class: 'vf-btn vf-btn--sm' }, 'Retry');
const note = h('div', { class: 'vv-waiting', role: 'status' }, text, retry);
note.hidden = true;
stage.append(note);
let timer = 0;
/** Why the shown frame has no picture, and gets none by waiting; empty while it may still come. */
let missing = '';

function say(): void {
    timer = 0;
    const frame = `frame ${frameNumber(inView.index)}`;
    text.textContent = missing || (isPictured() ? 'Loading the video…' : `Loading ${frame}…`);
    retry.hidden = !missing;
    note.hidden = false;
}

/** From now on a picture is waited for; a longer wait is said. */
export function waitForPicture(): void {
    missing = '';
    if (note.hidden) timer ||= window.setTimeout(say, PATIENCE_MS);
    else say();
}

export function pictureCame(): void {
    missing = '';
    window.clearTimeout(timer);
    timer = 0;
    note.hidden = true;
}

/** The shown frame gets no picture: it alone cannot be edited. `again` tries once more. */
export function pictureFailed(isDamaged: boolean, again: () => void): void {
    window.clearTimeout(timer);
    const frame = `Frame ${frameNumber(inView.index)}`;
    missing = isDamaged ? `${frame} cannot be shown: the video is damaged here, or ends before it` : `${frame} did not arrive`;
    retry.onclick = again;
    say();
}

/** Whether what is on the canvas is the frame that would be edited; if not, says what is being waited for. */
export function canEdit(): boolean {
    if (isPictured()) return true;
    window.clearTimeout(timer);
    say();
    return false;
}

// Playing, but nothing to show: 'playing' comes when there is again.
video.addEventListener('waiting', () => { if (!video.paused) waitForPicture(); });
video.addEventListener('playing', pictureCame);
