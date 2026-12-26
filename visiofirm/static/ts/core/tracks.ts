/** What a video's tracks are called: by their class, and their place in it. */
import type { VideoTrack } from './types.js';

/** The 3 of "box #3", by the id of the track. */
export function placesOf(tracks: readonly VideoTrack[]): Map<number, number> {
    const counts = new Map<string, number>();
    return new Map(tracks.map(({ id, label }) => {
        const place = (counts.get(label) ?? 0) + 1;
        counts.set(label, place);
        return [id, place];
    }));
}
