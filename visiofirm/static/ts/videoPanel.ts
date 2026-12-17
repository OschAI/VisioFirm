/**
 * The video editor's side panel for the selected object: its track, per-track
 * and per-frame attributes, and (for a pose) its joints and keyframe actions.
 */
import { keypointName, updateKeypointsBox } from './annotypes/keypoints.js';
import { attributesChanged } from './attributeMode.js';
import { h } from './dom.js';
import { attributeLabel, renderAttributeForm, showIfMatches, type AttributeForm } from './fields/index.js';
import { keyOfAction } from './actions.js';
import { api } from './api.js';
import { readConfig } from './dom.js';
import type { AppConfig } from './types.js';
import {
    attributesByScope, ensureTrack, saveFrameAttribute, setLocalTrackValue,
} from './videoTracks.js';
import { globals, onVideoSelection, trackById, videoSchema } from './video_globals.js';
import { claim } from './video_utils.js';
import { keyCaps } from './ui/keyCaps.js';
import { notify, notifyError } from './ui/tray.js';
import type { Annotation, AttributeDef, FrameAttributeRange, Keypoint } from './types.js';

const SCOPE_OPTIONS: Array<[FrameAttributeRange, string, string]> = [
    ['frame', 'This frame', 'Only this frame changes'],
    ['next', 'Until next change', 'From this frame until the next change on the track'],
    ['end', 'To track end', 'From this frame to the end of the track'],
];

/** The selected object's forms: per track, then per frame. */
let forms: AttributeForm[] = [];

function host(): HTMLElement | null {
    return document.getElementById('video-object-panel');
}

function sectionTitle(text: string, meta?: string): HTMLElement {
    return h('div', { class: 'vv-object__section-head' },
        h('h3', { class: 'vv-object__heading' }, text),
        meta ? h('span', { class: 'vv-object__meta' }, meta) : null);
}

function scopeSwitch(): HTMLElement {
    return h('div', { class: 'vv-scope', role: 'group', 'aria-label': 'A per-frame change applies' },
        ...SCOPE_OPTIONS.map(([value, label, tip]) => {
            const button = h('button', {
                type: 'button',
                class: `vv-scope__btn${globals.frameEditScope === value ? ' is-active' : ''}`,
                'aria-pressed': String(globals.frameEditScope === value),
                'data-scope': value,
                'data-tip': tip,
                onclick: () => {
                    globals.frameEditScope = value;
                    const group = button.parentElement;
                    for (const other of group?.querySelectorAll<HTMLButtonElement>('.vv-scope__btn') ?? []) {
                        const on = other.dataset.scope === value;
                        other.classList.toggle('is-active', on);
                        other.setAttribute('aria-pressed', String(on));
                    }
                },
            }, label);
            return button;
        }));
}

/** Set a per-track attribute; throws what the server refused. */
async function setTrackAttribute(trackId: number, key: string, value: unknown): Promise<void> {
    const result = await api.videos.setTrackAttribute(projectName(), trackId, key, value);
    setLocalTrackValue(trackId, key, result.value);
    attributesChanged();
    globals.actions.draw?.();
    globals.actions.refreshTimeline?.();
}

/** Set a per-frame attribute over the frames the scope switch says; resolves to why it could not, if so. */
async function setFrameAttribute(annotation: Annotation, key: string, value: unknown): Promise<string | null> {
    const project = projectName();
    const videoId = globals.currentVideoId;
    if (videoId === null) return null;
    // The frame it was set on, whichever is shown once the frame is saved.
    const frame = globals.frames[globals.currentFrameIndex]?.frame_number ?? 0;
    if (annotation.track_id == null) await ensureTrack(project, videoId, annotation);
    if (annotation.track_id == null) return 'This object has no track yet';
    if (await globals.actions.saveFrames?.() === false) return 'Could not save the frame first';
    const result = await saveFrameAttribute(
        project, annotation.track_id, key, value, frame, globals.frameEditScope, globals.annotationMap,
    );
    attributesChanged();
    globals.actions.draw?.();
    globals.actions.refreshTimeline?.();
    return !result.frames.length && result.scope === 'frame' ? 'No saved frame of this track here' : null;
}

/** The attributes to fill for an object, per track then per frame, with their values on this frame. */
export function attributesOf(annotation: Annotation): Array<{ defn: AttributeDef; value: unknown }> {
    const { track, frame } = attributesByScope(annotation.label);
    const perTrack = trackById(annotation.track_id)?.attributes ?? {};
    const shown = (defs: AttributeDef[], own: Record<string, unknown>): Array<{ defn: AttributeDef; value: unknown }> => {
        const values = Object.fromEntries(defs.map((defn) => [defn.key, own[defn.key] ?? defn.default]));
        return defs.filter((defn) => showIfMatches(defn, values)).map((defn) => ({ defn, value: values[defn.key] }));
    };
    return [...shown(track, perTrack), ...shown(frame, annotation.attributes ?? {})];
}

/** Set an attribute from the keyboard; the panel shows it once the server has it. */
export async function setAttribute(annotation: Annotation, key: string, value: unknown): Promise<void> {
    const perTrack = attributesByScope(annotation.label).track.some((defn) => defn.key === key);
    try {
        if (perTrack && annotation.track_id == null && globals.currentVideoId !== null) {
            await ensureTrack(projectName(), globals.currentVideoId, annotation);
        }
        const problem = !perTrack ? await setFrameAttribute(annotation, key, value)
            : annotation.track_id == null ? 'This object has no track yet'
                : await setTrackAttribute(annotation.track_id, key, value).then((): null => null);
        renderVideoPanel();
        if (problem) notify({ tone: 'warn', title: `Could not set ${attributeLabel(key).toLowerCase()}`, body: problem });
    } catch (error) {
        notifyError('Could not save the attribute', error);
    }
}

/** Put the focus on one attribute's control. */
export function focusAttribute(key: string): void {
    for (const form of forms) form.focus(key);
}

function renderTrackForm(defs: AttributeDef[], trackId: number): HTMLElement {
    const form: AttributeForm = renderAttributeForm(defs, trackById(trackId)?.attributes ?? {}, {
        idPrefix: 'vtrk',
        onChange: (key, value) => {
            setTrackAttribute(trackId, key, value).catch((error: unknown) => {
                form.setError(key, 'Could not save');
                notifyError('Could not save the track attribute', error);
            });
        },
    });
    forms.push(form);
    return h('div', { class: 'vv-object__section' },
        sectionTitle('Per track'),
        form.element);
}

function projectName(): string {
    return readConfig<AppConfig>().projectName;
}

function renderFrameForm(annotation: Annotation, defs: AttributeDef[]): HTMLElement {
    const form: AttributeForm = renderAttributeForm(defs, annotation.attributes ?? {}, {
        idPrefix: 'vfr',
        onChange: (key, value) => {
            setFrameAttribute(annotation, key, value).then((problem) => form.setError(key, problem), (error: unknown) => {
                form.setError(key, 'Could not save');
                notifyError('Could not save the attribute', error);
            });
        },
    });
    forms.push(form);
    return h('div', { class: 'vv-object__section' },
        sectionTitle('Per frame'),
        h('p', { class: 'vv-object__scope-label' }, 'A per-frame change applies'),
        scopeSwitch(),
        form.element);
}

function renderKeypoints(annotation: Annotation): HTMLElement {
    const schema = videoSchema(annotation.label);
    const skeleton = schema?.skeleton ?? null;
    const points = annotation.keypoints ?? [];
    const total = Math.max(skeleton?.points.length ?? 0, points.length);
    const placed = points.filter(([, , v]) => v > 0).length;
    const hidden = total - placed;
    const keyframed = annotation.isPreannotation ? 0 : placed;
    const interpolated = annotation.isPreannotation ? placed : 0;
    const lastFrame = globals.frames[globals.frames.length - 1]?.frame_number ?? 0;

    const counts = h('p', { class: 'vv-object__counts' },
        h('strong', {}, String(keyframed)), ' keyframed, ',
        h('strong', {}, String(interpolated)), ' interpolated, ',
        h('strong', {}, String(hidden)), ' not visible');

    const trackButton = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm vf-btn--primary',
        onclick: () => globals.actions.trackSelectedKeypoints?.(),
    }, h('i', { class: 'fas fa-route', 'aria-hidden': 'true' }),
        ` Track points → ${lastFrame}`);

    const makeButton = h('button', {
        type: 'button', class: 'vf-btn vf-btn--sm',
        disabled: !annotation.isPreannotation,
        'data-tip': 'Make this frame a keyframe for the track', 'data-action': 'video.keyframe',
        onclick: () => globals.actions.makeKeyframe?.(),
    }, 'Make keyframe ', keyOfAction('video.keyframe') ? keyCaps(keyOfAction('video.keyframe')) : null);

    const rows: HTMLElement[] = [];
    for (let index = 0; index < total; index++) {
        const point = points[index] ?? [0, 0, 0];
        const name = keypointName(skeleton, index);
        const states: Array<[0 | 1 | 2, string, string]> = [
            [2, 'V', 'visible'], [1, 'O', 'occluded'], [0, 'N', 'not labelled'],
        ];
        const buttons = states.map(([value, letter, meaning]) => h('button', {
            type: 'button',
            class: `ma-kp-btn${point[2] === value ? ' is-active' : ''}`,
            'aria-pressed': String(point[2] === value),
            'aria-label': `${name}: ${meaning}`,
            'data-v': String(value),
            onclick: () => {
                if (!annotation.keypoints) return;
                globals.actions.snapshot?.();
                claim(annotation);
                annotation.keypoints[index] = [point[0], point[1], value] as Keypoint;
                updateKeypointsBox(annotation);
                globals.actions.edited?.();
                globals.actions.draw?.();
                renderVideoPanel();
            },
        }, letter));
        rows.push(h('li', { class: 'ma-kp-row', 'data-index': String(index) },
            h('span', { class: 'ma-kp-name' }, name),
            h('span', { class: 'ma-kp-states', role: 'group', 'aria-label': `${name} visibility` }, ...buttons)));
    }

    return h('div', { class: 'vv-object__section' },
        sectionTitle('Keypoints on frame', `${placed} / ${total}`),
        counts,
        h('div', { class: 'vv-object__actions' }, trackButton, makeButton),
        h('p', { class: 'vv-object__note' },
            'Tracking follows each point with optical flow and snaps to the next keyframe, spreading the drift back '
            + '(as box tracking does today). Interpolation is linear per point; a point not visible in either '
            + 'keyframe stays not visible.'),
        h('details', { class: 'vv-joints' },
            h('summary', {}, `Joints (${total})`),
            h('ol', { class: 'ma-kp-list' }, ...rows)));
}

/** "box #3", its track's place among those of its class, as the timeline counts them; the class alone without a track. */
export function objectName(annotation: Annotation): string {
    const track = trackById(annotation.track_id);
    if (!track) return annotation.label;
    const siblings = globals.tracks.filter(candidate => candidate.label === annotation.label);
    return `${annotation.label} #${siblings.findIndex(candidate => candidate.id === track.id) + 1}`;
}

export function renderVideoPanel(): void {
    const hostEl = host();
    if (!hostEl) return;
    const selected = globals.selectedAnnotation;
    forms = [];
    if (!selected) {
        hostEl.hidden = true;
        hostEl.replaceChildren();
        return;
    }
    hostEl.hidden = false;
    const label = selected.label;
    const { track: trackDefs, frame: frameDefs } = attributesByScope(label);
    const videoId = globals.currentVideoId;

    if (selected.track_id == null && !selected.isPreannotation && videoId !== null) {
        const pending = ensureTrack(projectName(), videoId, selected);
        void pending.then((id) => {
            if (id === null || globals.selectedAnnotation !== selected) return;
            globals.actions.refreshTimeline?.();
            renderVideoPanel();
        });
    }
    const track = trackById(selected.track_id);
    const title = `${objectName(selected)}${track ? ' · track' : selected.isPreannotation ? ' · tracked' : ''}`;
    const colour = globals.classColors[label] ?? '#64748b';

    const body: HTMLElement[] = [
        h('div', { class: 'ma-object__head vv-object__head' },
            h('span', { class: 'ma-object__dot', 'aria-hidden': 'true', style: `background:${colour}` }),
            h('div', { class: 'ma-object__title' },
                h('strong', {}, title),
                selected.isPreannotation
                    ? h('span', { class: 'ma-object__meta' }, selected.origin ?? 'tracked')
                    : null)),
    ];
    if (track && trackDefs.length) body.push(renderTrackForm(trackDefs, track.id));
    if (frameDefs.length) body.push(renderFrameForm(selected, frameDefs));
    if (selected.type === 'keypoints') body.push(renderKeypoints(selected));
    if (!track && !trackDefs.length && !frameDefs.length && selected.type !== 'keypoints') {
        body.push(h('p', { class: 'ma-muted vv-object__empty' }, 'No attributes on this class.'));
    }
    hostEl.replaceChildren(...body);
}

export function initVideoPanel(): void {
    onVideoSelection(() => renderVideoPanel());
    renderVideoPanel();
}
