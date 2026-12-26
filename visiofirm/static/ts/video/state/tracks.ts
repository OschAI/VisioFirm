/** The tracks of the open video: each object, through the frames it is on. */
import { placesOf } from '../../core/tracks.js';
import type { Annotation, VideoTrack } from '../../core/types.js';
import { requestTimeline } from './redraw.js';

let all: VideoTrack[] = [];
/** A track's place among those of its class, from 1. */
let places = new Map<number, number>();
let byId = new Map<number, VideoTrack>();
let version = 0;

/** Another number after each change of any track. */
export const tracksVersion = (): number => version;

export function setTracks(tracks: VideoTrack[]): void {
    all = tracks;
    byId = new Map(all.map((track) => [track.id, track]));
    places = placesOf(all);
    version++;
    requestTimeline();
}

export function addTrack(track: VideoTrack): void {
    if (!byId.has(track.id)) setTracks([...all, track]);
}

/** The server has these tracks as they are here, and those that are `gone` no more. */
export function takeTracks(now: readonly VideoTrack[], gone: readonly number[] = []): void {
    const others = all.filter(({ id }) => !gone.includes(id) && !now.some((track) => track.id === id));
    setTracks([...others, ...now].sort((a, b) => a.id - b.id));
}

/** The server has a track with another class by now. */
export function relabelTrack(id: number, label: string): void {
    const track = byId.get(id);
    if (!track || track.label === label) return;
    track.label = label;
    setTracks(all);
}

/** Set a value all of a track has; null and undefined take it away. */
export function setTrackValue(id: number, key: string, value: unknown): void {
    const track = byId.get(id);
    if (!track) return;
    if (value === undefined || value === null) delete track.attributes[key];
    else track.attributes[key] = value;
    version++;
    requestTimeline();
}

export const trackOf = ({ track_id }: Pick<Annotation, 'track_id'>): VideoTrack | undefined =>
    (track_id == null ? undefined : byId.get(track_id));

/** The 3 of "box #3"; undefined without a track. */
export const trackNumber = ({ track_id }: Pick<Annotation, 'track_id'>): number | undefined =>
    (track_id == null ? undefined : places.get(track_id));
