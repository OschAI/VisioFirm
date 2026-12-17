/**
 * Persistent video tracks in the editor: creating a track for a drawn object,
 * and applying track/per-frame attribute edits.
 */
import { api } from './api.js';
import { globals, trackById, videoSchema } from './video_globals.js';
import type { Annotation, AttributeDef, FrameAttributeRange, TrackAttributeResult } from './types.js';

/** The track creation promised for each annotation drawn before its track exists. */
const pendingTracks = new WeakMap<Annotation, Promise<number | null>>();

/**
 * Make sure a human annotation has a persistent track, creating one on the
 * server on first need. Tracked predictions already carry their track id.
 */
export function ensureTrack(
    projectName: string, videoId: number, annotation: Annotation, markDirty = true,
): Promise<number | null> {
    if (annotation.track_id != null) return Promise.resolve(annotation.track_id);
    if (annotation.isPreannotation) return Promise.resolve(null);
    const pending = pendingTracks.get(annotation);
    if (pending) return pending;
    const made: Promise<number | null> = api.videos.createTrack(projectName, videoId, annotation.label)
        .then((track) => {
            annotation.track_id = track.id;
            if (!globals.tracks.some(candidate => candidate.id === track.id)) globals.tracks.push(track);
            if (markDirty) {
                const index = globals.annotationMap.findIndex(frame => frame.includes(annotation));
                if (index >= 0) globals.dirty.add(index);
            }
            return track.id as number;
        }).catch((): null => {
            pendingTracks.delete(annotation);
            return null;
        });
    pendingTracks.set(annotation, made);
    return made;
}

/** Attribute definitions of one class split by scope. */
export function attributesByScope(label: string): { track: AttributeDef[]; frame: AttributeDef[] } {
    const schema = videoSchema(label);
    const defs = schema?.attributes ?? [];
    return {
        track: defs.filter(defn => defn.scope === 'track'),
        frame: defs.filter(defn => defn.scope !== 'track'),
    };
}

/** A human-readable value for a timeline lane or panel. */
export function attributeText(value: unknown): string {
    if (value === undefined || value === null) return '';
    if (typeof value === 'boolean') return value ? 'yes' : 'no';
    if (Array.isArray(value)) return value.join(', ');
    return String(value);
}

/** Store a track-scoped value locally, on the loaded track. */
export function setLocalTrackValue(trackId: number, key: string, value: unknown): void {
    const track = trackById(trackId);
    if (!track) return;
    if (value === undefined || value === null) delete track.attributes[key];
    else track.attributes[key] = value;
}

/** The frames of a track that an attribute result changed, with the new value. */
export function applyAttributeResult(
    result: TrackAttributeResult,
    annotationFrames: Annotation[][],
): void {
    if (result.scope !== 'frame') {
        setLocalTrackValue(result.track_id, result.key, result.value);
        return;
    }
    const changed = new Set(result.frames);
    globals.frames.forEach((frame, index) => {
        if (!changed.has(frame.frame_number)) return;
        for (const annotation of annotationFrames[index] ?? []) {
            if (annotation.track_id !== result.track_id) continue;
            if (!annotation.attributes) annotation.attributes = {};
            if (result.value === undefined || result.value === null) delete annotation.attributes[result.key];
            else annotation.attributes[result.key] = result.value;
        }
    });
}

/** Set a per-frame attribute on a track through the API, updating local rows on success. */
export async function saveFrameAttribute(
    projectName: string,
    trackId: number,
    key: string,
    value: unknown,
    fromFrame: number,
    until: FrameAttributeRange,
    annotationFrames: Annotation[][],
): Promise<TrackAttributeResult> {
    const result = await api.videos.setTrackAttribute(projectName, trackId, key, value, fromFrame, until);
    applyAttributeResult(result, annotationFrames);
    return result;
}
