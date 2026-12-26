/** The Track dialog: how to go through the selected frames, from the keyframes in them. */
import { api } from '../core/api.js';
import { h, plural, queryAll, requireId } from '../core/dom.js';
import { latest } from '../core/latest.js';
import type { Gpu, TrackingOptions, TrackMethod } from '../core/types.js';
import { failedLine, loadingLine } from '../ui/listState.js';
import { initModal } from '../ui/modal.js';
import { refreshSelect } from '../ui/select.js';
import { pause } from './player.js';
import { savedFirst } from './savedFirst.js';
import { videosAsked } from './saving.js';
import { clip, frameNumber } from './state/clip.js';
import { outlines, posed } from './state/page.js';
import { range } from './state/range.js';
import { track } from './tracking.js';
import { trackingRange, trackingSeeds } from './trackingSeeds.js';

/** What to expect of each OpenCV tracker, measured on a car growing as it nears. */
const TRACKER_NOTES: Record<string, string> = {
    csrt: 'accurate, follows scale',
    medianflow: 'smooth motion, follows scale',
    kcf: 'fast, fixed size',
    mil: 'fixed size',
    mosse: 'fastest, fixed size',
    boosting: 'fixed size',
    tld: 're-finds lost objects, jittery',
};

const METHOD_NAMES: Record<TrackMethod, string> = {
    interpolate: 'Interpolating', cv2: 'Tracking', sam2: 'Tracking with SAM 2.1',
    flow: 'Tracking points with optical flow', pose: 'Tracking points with the pose model',
};
const METHODS: readonly string[] = Object.keys(METHOD_NAMES);
const isMethod = (value: string | undefined): value is TrackMethod => value !== undefined && METHODS.includes(value);

const card = requireId('tracker-modal');
const modal = initModal(card);
const startButton = requireId<HTMLButtonElement>('start-tracking');
const cards = queryAll<HTMLButtonElement>('.method-option')
    .flatMap((button) => (isMethod(button.dataset.method) ? [{ button, method: button.dataset.method }] : []));
let options: TrackingOptions | null = null;
let chosen: TrackMethod | null = null;
const fills = latest();

function choose(method: TrackMethod | null): void {
    chosen = method;
    for (const { button, method: own } of cards) {
        button.classList.toggle('selected', own === method);
        button.setAttribute('aria-checked', String(own === method));
    }
    for (const panel of queryAll('.vv-options', card)) panel.hidden = panel.dataset.for !== method;
    startButton.disabled = method === null;
}

function fillSelect(id: string, values: string[], label: (value: string) => string, note = (_value: string): string => ''): void {
    requireId<HTMLSelectElement>(id).replaceChildren(...values.map((value) => {
        const option = new Option(label(value), value);
        if (note(value)) option.dataset.desc = note(value);
        return option;
    }));
}

/**
 * Only SAM draws outlines, so a segmentation project tracks with it alone;
 * keypoints use interpolation, optical flow or a pose model.
 */
function suits(method: TrackMethod): boolean {
    const followsPoints = method === 'flow' || method === 'pose';
    if (posed) return followsPoints || method === 'interpolate';
    return !followsPoints && (!outlines || method === 'sam2');
}

/** Offer the methods there are; why one cannot be picked is on its card, as a disabled button shows no tooltip. */
function offerMethods({ methods }: TrackingOptions, keyframes: number): void {
    for (const { button, method } of cards) {
        const needs = method === 'interpolate' ? 2 : 1;
        const reason = !methods.includes(method) ? 'Not installed on this server'
            : keyframes < needs ? `Needs ${plural(needs, 'keyframe')} in the range` : '';
        button.hidden = !suits(method);
        button.disabled = reason !== '';
        button.querySelector('.method-option__reason')?.remove();
        if (reason) button.append(h('em', { class: 'method-option__reason' }, reason));
    }
    choose(cards.find(({ button }) => !button.disabled && !button.hidden)?.method ?? null);
}

function describe(keyframes: number): void {
    const { start, end } = trackingRange();
    requireId('tracker-range').textContent = `Frames ${frameNumber(start)}–${frameNumber(end)} · ${plural(keyframes, 'keyframe')}`
        + (range.selected ? '' : ' (no range selected: the whole video)')
        + (keyframes ? '' : '. Draw a box on a frame in the range first: that frame becomes a keyframe.');
}

/** What this server can track with, asked once; the dialog says how that goes. */
async function loadOptions(): Promise<TrackingOptions | null> {
    if (options) return options;
    const state = requireId('tracker-state');
    state.replaceChildren(loadingLine('the ways to track'));
    try {
        options = await api.videos.trackingOptions();
        state.replaceChildren();
    } catch {
        state.replaceChildren(failedLine('the ways to track', () => void fill()));
    }
    return options;
}

/** Offer what can be done with the frames in hand; nothing until that is known. */
async function fill(): Promise<void> {
    const isLatest = fills.begin();
    const keyframes = new Set(trackingSeeds(trackingRange()).map((seed) => seed.keyframe_frame)).size;
    describe(keyframes);
    for (const { button } of cards) button.hidden = true;
    choose(null);
    const found = await loadOptions();
    if (!found || !isLatest()) return;
    offerMethods(found, keyframes);
    fillSelect('tracker-type', found.opencv_trackers, (name) => name.toUpperCase(), (name) => TRACKER_NOTES[name] ?? '');
    sayMissing(found);
    fillSelect('sam-model', found.sam_models,
        (name) => name.replace('facebook/sam2.1-hiera-', 'SAM 2.1 ').replace('base-plus', 'base+'));
    offerGpu(found.gpu);
}

/** Why some of OpenCV's trackers are not in the menu, and what brings them there. */
function sayMissing({ opencv_missing: missing, opencv_hint: hint }: TrackingOptions): void {
    const note = requireId('tracker-missing');
    note.hidden = !missing.length;
    note.replaceChildren(`Not installed on this server: ${missing.map((name) => name.toUpperCase()).join(', ')}. `
        + 'Another package replaced VisioFirm\'s OpenCV; whoever runs the server brings them back with ', h('code', {}, hint ?? 'visiofirm doctor'));
}

function offerGpu(gpu: Gpu | null): void {
    const option = requireId<HTMLOptionElement>('sam-gpu');
    option.disabled = !gpu;
    if (gpu) option.value = gpu;
    refreshSelect(requireId<HTMLSelectElement>('sam-device'));
}

export async function openTracker(): Promise<void> {
    if (!clip.frames.length) return;
    pause();
    // Tracking reads the keyframes from the server.
    const isLatest = videosAsked.watch();
    if (!(await savedFirst('Tracking not started')) || !isLatest() || !clip.frames.length) return;
    const filled = fill();
    // Known already: the dialog opens on the first way there is.
    if (options) await filled;
    modal.open();
}

function run(): void {
    const videoId = clip.id;
    if (!chosen || videoId === null) return;
    const frames = trackingRange();
    const [first, last] = [frameNumber(frames.start), frameNumber(frames.end)];
    const valueOf = (id: string): string | undefined => requireId<HTMLSelectElement>(id).value || undefined;
    // The tray follows the run: the video stays in reach meanwhile.
    modal.close();
    void track(videoId, {
        method: chosen,
        kind: posed ? 'keypoints' : 'shape',
        start_frame: first,
        end_frame: last,
        annotations: trackingSeeds(frames),
        tracker_type: valueOf('tracker-type'),
        use_keyframes: requireId<HTMLInputElement>('use-keyframes').checked,
        output_type: outlines ? 'mask' : 'bbox',
        sam_model: valueOf('sam-model'),
        device: valueOf('sam-device'),
    }, `${METHOD_NAMES[chosen]} frames ${first}–${last}`, 'Could not start tracking');
}

export function initTrackDialog(): void {
    for (const { button, method } of cards) button.addEventListener('click', () => choose(method));
    startButton.addEventListener('click', run);
    requireId('vf-tracker-btn').addEventListener('click', () => void openTracker());
}
