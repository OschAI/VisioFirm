/**
 * What an annotation is drawn as, with the geometry that goes with it.
 *
 * Every shape's geometry is optional in `Annotation`, as each type has another.
 * One of these says both that it is that shape and that its numbers are there;
 * an object without them has no place on the image, so nothing draws or picks it.
 */
import type { Annotation, AnnotationKind, Box3D, Keypoint, Mask, Point } from '../types.js';

/** What a person calls a shape. */
export const SHAPE_NAME: Record<AnnotationKind, string> = {
    rect: 'rectangle', obbox: 'rotated box', polygon: 'polygon', polyline: 'polyline', point: 'point',
    keypoints: 'pose', box3d: '3D box', mask: 'mask', classification: 'class of the image', geometry: 'mark on the timeline',
};

export interface Placed {
    x: number;
    y: number;
    width: number;
    height: number;
}

export type BoxShape = Annotation & Placed & { type: 'rect' | 'obbox' };
export type PathShape = Annotation & { type: 'polygon' | 'polyline'; points: Point[] };
export type PointShape = Annotation & { type: 'point'; points: [Point, ...Point[]] };
export type PoseShape = Annotation & { type: 'keypoints'; keypoints: Keypoint[] };
export type Box3DShape = Annotation & { type: 'box3d'; box3d: Box3D };
export type MaskShape = Annotation & Placed & { type: 'mask'; mask: Mask };

export const isPlaced = <T extends Annotation>(a: T): a is T & Placed =>
    a.x !== undefined && a.y !== undefined && a.width !== undefined && a.height !== undefined;

/** A rectangle or an oriented box. */
export const isBox = (a: Annotation): a is BoxShape => (a.type === 'rect' || a.type === 'obbox') && isPlaced(a);
/** How far across the screen the pointer goes, in pixels, before a press is a drag and not a click. */
const DRAGS_FROM = 3;
/** Whether a rectangle was dragged out, at this zoom, rather than clicked: an object may be a few pixels of the picture. */
export const isDrawn = ({ width, height }: Placed, zoom: number): boolean =>
    width > 0 && height > 0 && Math.hypot(width, height) * zoom >= DRAGS_FROM;
/** A polygon or a polyline, one of no points included. */
export const isPath = (a: Annotation): a is PathShape => (a.type === 'polygon' || a.type === 'polyline') && a.points !== undefined;
export const isPoint = (a: Annotation): a is PointShape => a.type === 'point' && a.points?.[0] !== undefined;
export const isPose = (a: Annotation): a is PoseShape => a.type === 'keypoints' && a.keypoints !== undefined;
export const isBox3D = (a: Annotation): a is Box3DShape => a.type === 'box3d' && Boolean(a.box3d);
export const isMask = (a: Annotation): a is MaskShape => Boolean(a.mask) && isPlaced(a);
