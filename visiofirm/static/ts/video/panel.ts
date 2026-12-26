/**
 * The video editor's side panel for the selected object: its track, per-track
 * and per-frame attributes, and (for a pose) its joints and keyframe actions.
 */
import { isPose } from '../core/annotypes/shapes.js';
import { h, requireId, setPicked } from '../core/dom.js';
import type { Annotation, AttributeDef, FrameAttributeRange } from '../core/types.js';
import { attributesChanged } from '../editor/shared/attributeMode.js';
import { attributeLabel, renderAttributeForm, showIfMatches, type AttributeForm } from '../ui/fields/index.js';
import { notify, notifyError } from '../ui/tray.js';
import { saveAttribute } from './changes.js';
import { onEdit } from './edits.js';
import { sectionTitle } from './panelParts.js';
import { renderPose } from './posePanel.js';
import { reclass } from './reclass.js';
import { saveFrames } from './saving.js';
import { clip, frameNumber } from './state/clip.js';
import { inView, onRead } from './state/frames.js';
import { colourOf, tasks, writable } from './state/page.js';
import { isWaiting, onRefused, refusalOf } from './state/refused.js';
import { onSelection, selection } from './state/selection.js';
import { trackNumber, trackOf } from './state/tracks.js';
import { isStored } from './state/unsent.js';
import { attributesByScope, ensureTrack, onTrackMade } from './tracks.js';
import { saidIfLong } from './turns.js';

const SCOPES: ReadonlyArray<{ until: FrameAttributeRange; label: string; tip: string }> = [
    { until: 'frame', label: 'This frame', tip: 'Only this frame changes' },
    { until: 'next', label: 'Until next change', tip: 'From this frame until the next change on the track' },
    { until: 'end', label: 'To track end', tip: 'From this frame to the end of the track' },
];

const host = requireId('video-object-panel');
/** How long a per-frame attribute edit lasts. */
let until: FrameAttributeRange = 'next';
/** The selected object's forms: per track, then per frame. */
let forms: AttributeForm[] = [];

function scopeSwitch(): HTMLElement {
    const buttons = SCOPES.map(({ until: scope, label, tip }) => h('button', {
        type: 'button', class: `vv-scope__btn${until === scope ? ' is-active' : ''}`, 'aria-pressed': String(until === scope),
        'data-scope': scope, 'data-tip': tip,
        onclick: () => {
            until = scope;
            for (const button of buttons) setPicked(button, button.dataset.scope === scope);
        },
    }, label));
    return h('div', { class: 'vv-scope', role: 'group', 'aria-label': 'A per-frame change applies' }, ...buttons);
}

const isPerTrack = ({ label }: Annotation, key: string): boolean => attributesByScope(label).track.some((defn) => defn.key === key);

/** Set an attribute of an object, over all of its track or the frames the scope switch says; resolves to why it could not, if so. */
async function store(annotation: Annotation, key: string, value: unknown): Promise<string | null> {
    const videoId = clip.id;
    if (videoId === null) return 'No video is open';
    // The frame it was set on and as far as was asked, whatever is shown once the frame is saved.
    const from = { frame: frameNumber(inView.index), until };
    const trackId = await saidIfLong(ensureTrack(videoId, annotation));
    if (trackId === null) return 'This object has no track yet';
    if (isPerTrack(annotation, key)) {
        await saveAttribute(videoId, trackId, key, value);
        attributesChanged();
        return null;
    }
    await saidIfLong(saveFrames());
    if (!isStored(videoId, from.frame)) return 'Could not save the frame first';
    const result = await saveAttribute(videoId, trackId, key, value, from);
    attributesChanged();
    return !result.frames.length && result.scope === 'frame' ? 'No saved frame of this track here' : null;
}

/** The attributes to fill for an object, per track then per frame, with their values on this frame. */
export function attributesOf(annotation: Annotation): Array<{ defn: AttributeDef; value: unknown }> {
    const { track, frame } = attributesByScope(annotation.label);
    const shown = (defs: AttributeDef[], own: Record<string, unknown> = {}): Array<{ defn: AttributeDef; value: unknown }> => {
        const values = Object.fromEntries(defs.map((defn) => [defn.key, own[defn.key] ?? defn.default]));
        return defs.filter((defn) => showIfMatches(defn, values)).map((defn) => ({ defn, value: values[defn.key] }));
    };
    return [...shown(track, trackOf(annotation)?.attributes), ...shown(frame, annotation.attributes)];
}

/** Set an attribute from the keyboard; the panel shows it once the server has it. */
export async function setAttribute(annotation: Annotation, key: string, value: unknown): Promise<void> {
    try {
        const problem = await store(annotation, key, value);
        renderPanel();
        if (problem) notify({ tone: 'warn', title: `Could not set ${attributeLabel(key).toLowerCase()}`, body: problem });
    } catch (error) {
        notifyError('Could not save the attribute', error);
    }
}

/** Put the focus on one attribute's control. */
export function focusAttribute(key: string): void {
    for (const form of forms) form.focus(key);
}

function formOf(annotation: Annotation, defs: AttributeDef[], values: Record<string, unknown> = {}, idPrefix: string): HTMLElement {
    const form: AttributeForm = renderAttributeForm(defs, values, {
        idPrefix,
        disabled: !writable,
        onChange: (key, value) => {
            store(annotation, key, value).then((problem) => form.setError(key, problem), (error: unknown) => {
                form.setError(key, 'Could not save');
                notifyError('Could not save the attribute', error);
            });
        },
    });
    forms.push(form);
    return form.element;
}

const section = (...parts: HTMLElement[]): HTMLElement => h('div', { class: 'vv-object__section' }, ...parts);

/** "box #3", its track's place among those of its class, as the timeline counts them; the class alone without a track. */
export function objectName(annotation: Annotation): string {
    const number = trackNumber(annotation);
    return number ? `${annotation.label} #${number}` : annotation.label;
}

function heading(annotation: Annotation): HTMLElement {
    const what = trackOf(annotation) ? ' · track' : annotation.isPreannotation ? ' · tracked' : '';
    return h('div', { class: 'ma-object__head vv-object__head' },
        h('span', { class: 'ma-object__dot', 'aria-hidden': 'true', style: `background:${colourOf(annotation.label, '#64748b')}` }),
        h('div', { class: 'ma-object__title' },
            h('strong', {}, `${objectName(annotation)}${what}`),
            annotation.isPreannotation ? h('span', { class: 'ma-object__meta' }, annotation.origin ?? 'tracked') : null));
}

/** Give a shape a person drew its track; the panel then says which. */
async function follow(annotation: Annotation): Promise<void> {
    if (!writable || clip.id === null || annotation.track_id != null || annotation.isPreannotation || selection.justDrawn) return;
    // Refused, its frame's save says why.
    const id = await ensureTrack(clip.id, annotation).catch((): null => null);
    if (id !== null && selection.annotation === annotation) renderPanel();
}

/** Why an object is not stored, and for one the server refused, another class to give it. */
function notStored(annotation: Annotation): HTMLElement[] {
    const refusal = refusalOf(annotation);
    if (refusal !== null) {
        const names = new Set([annotation.label, ...(tasks[0]?.classes ?? [])]);
        const choice = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': 'Class', disabled: !writable },
            ...Array.from(names, (name) => new Option(name, name, false, name === annotation.label)));
        choice.addEventListener('change', () => reclass(annotation, choice.value));
        return [h('p', { class: 'vv-object__refused' }, `Not saved: ${refusal}`), choice];
    }
    if (!isWaiting(annotation)) return [];
    const first = inView.annotations.find((other) => refusalOf(other) !== null);
    return [h('p', { class: 'vv-object__waits' }, first
        ? `Not saved yet: it waits for ${objectName(first)}, which was refused.` : 'Not saved yet: it is stored with the next save.')];
}

/** The attributes of an object's track, once it has one. */
function trackSection(annotation: Annotation): HTMLElement[] {
    const track = trackOf(annotation);
    const { track: defs } = attributesByScope(annotation.label);
    return track && defs.length ? [section(sectionTitle('Per track'), formOf(annotation, defs, track.attributes, 'vtrk'))] : [];
}

export function renderPanel(): void {
    const selected = selection.annotation;
    forms = [];
    host.hidden = !selected;
    if (!selected) {
        host.replaceChildren();
        return;
    }
    void follow(selected);
    const { track: perTrack, frame: perFrame } = attributesByScope(selected.label);
    const track = trackOf(selected);
    const body = [heading(selected)];
    body.push(...notStored(selected));
    body.push(...trackSection(selected));
    if (perFrame.length) {
        body.push(section(
            sectionTitle('Per frame'),
            ...(writable ? [h('p', { class: 'vv-object__scope-label' }, 'A per-frame change applies'), scopeSwitch()] : []),
            formOf(selected, perFrame, selected.attributes, 'vfr')));
    }
    if (isPose(selected)) body.push(renderPose(selected));
    else if (!track && !perTrack.length && !perFrame.length) {
        body.push(h('p', { class: 'ma-muted vv-object__empty' }, 'No attributes on this class.'));
    }
    host.replaceChildren(...body);
}

/** Name the track an object got, with its attributes; what is being typed below stays. */
function showTrack(annotation: Annotation): void {
    if (selection.annotation === annotation) host.querySelector('.vv-object__head')?.replaceWith(heading(annotation), ...trackSection(annotation));
}

export function initPanel(): void {
    onTrackMade(showTrack);
    onSelection(renderPanel);
    onEdit(renderPanel);
    onRead(renderPanel);
    onRefused(renderPanel);
    renderPanel();
}
