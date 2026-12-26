/**
 * Persistent video tracks: creating one for a drawn object, and the
 * attributes of a track and of each frame it is on.
 */
import { shapeOf } from '../core/annotypes/identity.js';
import { api } from '../core/api.js';
import type { Annotation, AttributeDef } from '../core/types.js';
import { clip, frameNumber } from './state/clip.js';
import { annotationsChanged, inView, markEdited } from './state/frames.js';
import { projectName, schemaOf } from './state/page.js';
import { addTrack } from './state/tracks.js';
import { isStored } from './state/unsent.js';
import { inTurn } from './turns.js';

/** The track made for each shape drawn, and its class: a state undo brings back may be of before its track was there. */
const made = new Map<symbol, { label: string; track: number }>();

/** Give these the tracks made for them since they were copied. */
export function rejoinTracks(annotations: readonly Annotation[]): void {
    for (const annotation of annotations) {
        const own = made.get(shapeOf(annotation));
        if (own?.label === annotation.label) annotation.track_id ??= own.track;
    }
}

const followers: Array<(annotation: Annotation) => void> = [];

/** Told of a shape that got its track. */
export function onTrackMade(follow: (annotation: Annotation) => void): void {
    followers.push(follow);
}

/**
 * The persistent track of a shape that is being saved, made on the server on
 * first need; null for a prediction without one, and the server's error when
 * it cannot. Tracked predictions already carry their track id.
 */
export async function trackOfSaved(videoId: number, annotation: Annotation): Promise<number | null> {
    rejoinTracks([annotation]);
    if (annotation.track_id != null) return annotation.track_id;
    if (annotation.isPreannotation) return null;
    const { label } = annotation;
    const track = await api.videos.createTrack(projectName, videoId, label);
    made.set(shapeOf(annotation), { label, track: track.id });
    // Another video may be open by now, with tracks of its own.
    if (clip.id === videoId) addTrack(track);
    // Of another class by now, it gets a track of that one.
    if (annotation.label !== label) return trackOfSaved(videoId, annotation);
    annotation.track_id = track.id;
    annotationsChanged();
    for (const follow of followers) follow(annotation);
    return track.id;
}

/** The same outside of a save: a frame the server has is then to be saved again. */
export async function ensureTrack(videoId: number, annotation: Annotation): Promise<number | null> {
    rejoinTracks([annotation]);
    if (annotation.track_id != null) return annotation.track_id;
    return inTurn(videoId, async () => {
        const before = annotation.track_id;
        const id = await trackOfSaved(videoId, annotation);
        const index = inView.all.findIndex((frame) => frame.includes(annotation));
        if (before == null && id !== null && index >= 0 && isStored(videoId, frameNumber(index))) markEdited(index);
        return id;
    });
}

/** Attribute definitions of one class split by scope. */
export function attributesByScope(label: string): { track: AttributeDef[]; frame: AttributeDef[] } {
    const defs = schemaOf(label)?.attributes ?? [];
    return {
        track: defs.filter((defn) => defn.scope === 'track'),
        frame: defs.filter((defn) => defn.scope !== 'track'),
    };
}

/** A human-readable value for a timeline lane or panel. */
export function attributeText(value: unknown): string {
    if (value === undefined || value === null) return '';
    if (typeof value === 'boolean') return value ? 'yes' : 'no';
    if (Array.isArray(value)) return value.join(', ');
    return String(value);
}
