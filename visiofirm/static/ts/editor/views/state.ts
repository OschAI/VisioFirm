/** Which of an image's views shows, and the 3D viewer once there is one. */
import { latest } from '../../core/latest.js';
import type { SceneInfo } from '../../core/types.js';
import type { View3D } from '../../scene3d/pointCloudView.js';
import { inView } from '../state/image.js';
import { filenameOf, media } from '../state/page.js';
import { requestDraw } from '../state/redraw.js';

/** The photograph, the depth a model estimated for it, or both as a point cloud. */
export type ViewMode = 'image' | 'depth' | '3d';

interface Views {
    shown: ViewMode;
    /** Made when it is needed, and there until it is left. */
    viewer: View3D | null;
    /** The scene in the viewer, once it is converted. */
    scene: SceneInfo | null;
}

export const isScene = media === 'scene';

// A scene is only ever shown in 3D.
const state: Views = { shown: isScene ? '3d' : 'image', viewer: null, scene: null };

export const views: Readonly<Views> = state;

export function setShownView(shown: ViewMode): void {
    state.shown = shown;
    requestDraw();
}

export function setViewer(viewer: View3D | null): void {
    state.viewer = viewer;
    requestDraw();
}

export function setScene(scene: SceneInfo | null): void {
    state.scene = scene;
}

/** The changes of view and of image: what an earlier one was waiting for is not shown. */
export const viewChanges = latest();

/** The name of the image or scene in view; empty before the first. */
export const shownName = (): string => filenameOf(inView.url);
