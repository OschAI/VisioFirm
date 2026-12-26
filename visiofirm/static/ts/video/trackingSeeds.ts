/** What tracking starts from: the keyframes, which people drew, never earlier tracker output. */
import { isPose } from '../core/annotypes/shapes.js';
import type { Annotation, TrackSeed } from '../core/types.js';
import { boundsOf } from '../editor/shared/bounds.js';
import { frameNumber, lastIndex } from './state/clip.js';
import { annotationsOn } from './state/frames.js';
import { posed } from './state/page.js';
import { range, type FrameRange } from './state/range.js';

/** The frames to track through: the selection, or the whole video. */
export const trackingRange = (): FrameRange => range.selected ?? { start: 0, end: lastIndex() };

/** A drawn shape as a keyframe of its track; null for one that has no place to follow. */
export function seedOf(annotation: Annotation, frame: number): TrackSeed | null {
    const { label, attributes, track_id } = annotation;
    const seed: TrackSeed = {
        label, keyframe_frame: frame, ...(attributes ? { attributes } : {}), ...(track_id != null ? { track_id } : {}),
    };
    if (posed || isPose(annotation)) return isPose(annotation) ? { ...seed, keypoints: annotation.keypoints } : null;
    const bounds = boundsOf(annotation);
    return bounds && { ...seed, bbox: [bounds.x, bounds.y, bounds.width, bounds.height] };
}

export function trackingSeeds({ start, end }: FrameRange): TrackSeed[] {
    const seeds: TrackSeed[] = [];
    for (let index = start; index <= end; index++) {
        for (const annotation of annotationsOn(index)) {
            const seed = annotation.isPreannotation ? null : seedOf(annotation, frameNumber(index));
            if (seed) seeds.push(seed);
        }
    }
    return seeds;
}
