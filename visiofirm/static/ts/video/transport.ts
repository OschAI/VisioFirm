/** The buttons under the video: playing it, stepping through it, and which frame that is. */
import { requireId } from '../core/dom.js';
import { setStepper } from '../ui/stepper.js';
import { notify } from '../ui/tray.js';
import { video } from './picture.js';
import { isPlaying, onFrame, onPlaying, pause, play, seek } from './player.js';
import { frameNumber, indexOf, lastIndex, secondsOf } from './state/clip.js';
import { annotationsOn, inView, onRead } from './state/frames.js';
import { setLooping } from './state/range.js';

const playButton = requireId<HTMLButtonElement>('play-pause');
const loopButton = requireId<HTMLButtonElement>('loop-btn');
const frameInput = requireId<HTMLInputElement>('frame-input');
const clock = requireId('current-time');
const length = requireId('clip-length');

function clockText(seconds: number): string {
    const minutes = Math.floor(seconds / 60);
    return `${String(minutes).padStart(2, '0')}:${(seconds - minutes * 60).toFixed(2).padStart(5, '0')}`;
}

function updateClock(): void {
    const number = frameNumber(inView.index);
    if (document.activeElement !== frameInput) setStepper(frameInput, number);
    clock.textContent = clockText(secondsOf(inView.index));
    length.textContent = ` / ${clockText(video.duration || secondsOf(lastIndex()))}`;
}

/** Stop, and go to a frame. */
export function goTo(index: number): void {
    pause();
    seek(index);
}

export const togglePlaying = (): void => (isPlaying() ? pause() : play());
export const toggleLoop = (): void => {
    const on = loopButton.getAttribute('aria-pressed') !== 'true';
    loopButton.setAttribute('aria-pressed', String(on));
    setLooping(on);
    // Without a range the browser itself begins again.
    video.loop = on;
};

const isKeyframe = (index: number): boolean => annotationsOn(index).some((annotation) => !annotation.isPreannotation);

/** Go to the next frame a person annotated, or the one before. */
export function stepKeyframe(step: 1 | -1): void {
    pause();
    for (let index = inView.index + step; index >= 0 && index <= lastIndex(); index += step) {
        if (!isKeyframe(index)) continue;
        seek(index);
        return;
    }
    notify({ tone: 'info', title: step > 0 ? 'No keyframe after this frame' : 'No keyframe before this frame' });
}

function showPlaying(): void {
    const playing = isPlaying();
    playButton.setAttribute('aria-pressed', String(playing));
    playButton.innerHTML = `<i class="fas fa-${playing ? 'pause' : 'play'}" aria-hidden="true"></i>`;
}

export function initTransport(): void {
    onFrame(updateClock);
    onRead(updateClock);
    onPlaying(showPlaying);
    playButton.addEventListener('click', togglePlaying);
    loopButton.addEventListener('click', toggleLoop);
    requireId('first-frame').addEventListener('click', () => goTo(0));
    requireId('last-frame').addEventListener('click', () => goTo(lastIndex()));
    requireId('prev-frame').addEventListener('click', () => goTo(inView.index - 1));
    requireId('next-frame').addEventListener('click', () => goTo(inView.index + 1));
    requireId('prev-keyframe').addEventListener('click', () => stepKeyframe(-1));
    requireId('next-keyframe').addEventListener('click', () => stepKeyframe(1));
    const rate = requireId<HTMLSelectElement>('playback-rate');
    // The default as well: that is what it plays at when it is loaded again.
    rate.addEventListener('change', () => { video.playbackRate = video.defaultPlaybackRate = Number(rate.value); });
    frameInput.addEventListener('change', () => {
        pause();
        const index = indexOf(Number(frameInput.value));
        if (index !== undefined) seek(index);
        else updateClock();
    });
    frameInput.addEventListener('keydown', (event) => { if (event.key === 'Enter') frameInput.blur(); });
}
