/**
 * The 3D viewer with the image's boxes in it.
 *
 * While it shows, it is the editor's canvas: the tools, buttons and keys
 * change the annotations as they always do, and the viewer is handed them to
 * show (see `OtherView`) instead of the canvas redrawing them.
 */
import { api } from '../../core/api.js';
import { byId, requireId, setPicked } from '../../core/dom.js';
import type { IsLatest } from '../../core/latest.js';
import { loadPart } from '../../core/loadPart.js';
import type { Annotation } from '../../core/types.js';
import type { CloudData } from '../../scene3d/cloudFile.js';
import type { View3D } from '../../scene3d/pointCloudView.js';
import { pushToUndoStack } from '../annotations.js';
import { markBox3DEdited, saveBox3DEdits } from '../box3dSaves.js';
import { inView, setAnnotations } from '../state/image.js';
import { projectName } from '../state/page.js';
import { select, selection } from '../state/selection.js';
import { work } from '../state/task.js';
import { inHand } from '../state/tool.js';
import { grid } from '../state/view.js';
import { isMarked } from '../state/objectMarks.js';
import { isAnnotationVisible } from '../state/visible.js';
import { bindPanel } from './boxPanel.js';
import { newBox } from './newBox.js';
import { isScene, setViewer, views } from './state.js';

/** Sample every Nth pixel. Two keeps a 1080p image near 260 000 points. */
const CLOUD_STRIDE = 2;

/** What the viewer holds. */
interface Filled {
    /** The annotation list it was last handed: another one means they changed elsewhere. */
    shown: Annotation[] | null;
    /** Whose boxes these are, by edit key; an edit of any other's is not this image's. */
    item: string | null;
    /**
     * Annotations the current filters keep out of the viewer.
     *
     * The viewer reports its own boxes back on every edit, and those become the
     * image's whole annotation set. Hand it a filtered list without remembering
     * the rest and hiding a class would silently delete every box in it the next
     * time the annotator nudged something.
     */
    withheld: Annotation[];
    /** The box selected in it, by index, so a change of selection is noticed. */
    selected: number;
}

const filled: Filled = { shown: null, item: null, withheld: [], selected: -1 };

/** The annotations were changed by the editor, not the viewer: undo, Delete, Ctrl+D, a paste. */
const changedElsewhere = (): boolean => inView.annotations !== filled.shown;

// Imported when asked for rather than at the top of the module: three.js is
// 2.1 MB, and an image project that never opens this view should not pay for it.
const viewerPart = () => loadPart(() => import('../../scene3d/pointCloudView.js'));

/** The points of one image, for the viewer. */
async function fetchCloud(name: string): Promise<CloudData> {
    const { decodeCloud } = await viewerPart();
    return decodeCloud(await api.depth.cloud(projectName, name, { stride: CLOUD_STRIDE }));
}

/** Read the points of the image in the viewer again: its depth was estimated anew. */
export async function reloadCloud(name: string, isLatest: IsLatest): Promise<void> {
    const cloud = await fetchCloud(name);
    if (!views.viewer || !isLatest()) return;
    views.viewer.setCloud(cloud);
    showUp(views.viewer);
}

/** Which way is up in the view, on the stage, for checking how it is levelled. */
export function showUp(viewer: View3D): void {
    requireId('view3d-stage').dataset.up = JSON.stringify(viewer.cameraUp());
}

/** Push the annotations into the viewer, splitting off the filtered ones. */
export function pushBoxes(): void {
    if (!views.viewer) return;
    const all = inView.annotations;
    const visible = all.filter(isAnnotationVisible);
    filled.shown = all;
    filled.withheld = all.filter((annotation) => !isAnnotationVisible(annotation));
    if (filled.item !== inView.editKey) {
        // The box selected on the photograph comes along: that is no change of selection, which would save.
        filled.selected = visible.filter((a) => a.type === 'box3d' && a.box3d).findIndex((a) => a === selection.annotation);
        filled.item = inView.editKey;
    }
    views.viewer.boxes.show(visible, selection.annotation);
    const hidden = byId('view3d-hidden');
    if (!hidden) return;
    const count = filled.withheld.filter((a) => a.type === 'box3d').length;
    hidden.textContent = count ? `${count} hidden by filters` : '';
}

/**
 * Have the viewer show what the editor now has. The next drawing does; an edit
 * that comes before it does so first, or it would change the boxes of before
 * and hand them back.
 */
export function catchUp(): void {
    if (changedElsewhere()) markBox3DEdited();
    pushBoxes();
}

/** Take the last image's boxes and points out of the viewer: what is on its way is another's. */
export function emptyViewer(): void {
    views.viewer?.clear();
    Object.assign(filled, { item: null, withheld: [], selected: -1 });
}

/**
 * Re-apply the class and confidence filters to the 3D view.
 *
 * Called from wherever those filters change. The 2D canvas redraws itself on
 * every such change; before this the 3D view just ignored them, so hiding a
 * class or moving the confidence slider did nothing to the boxes in the cloud.
 */
export function refreshBoxFilters(): void {
    if (views.shown === '3d') pushBoxes();
}

/** Whether the floor grid showed when the viewer was last left. */
let gridWas = true;

/** The viewer, made when it is needed. */
export async function openViewer(stage: HTMLElement): Promise<View3D> {
    const { View3D } = await viewerPart();
    if (views.viewer) return views.viewer;
    const viewer = new View3D(stage, {
        onChange: boxes => {
            if (filled.item !== inView.editKey) return;
            // Put the filtered-out boxes back: the viewer only ever knew
            // about the visible ones, and this list replaces the image's
            // annotations wholesale.
            setAnnotations([...filled.withheld, ...boxes]);
            filled.shown = inView.annotations;
            markBox3DEdited();
        },
        onSelect: (index, chosen) => {
            if (chosen && isMarked('locked', chosen)) {
                viewer.boxes.select(-1);
                return;
            }
            // The viewer reports every edit through here too, with the
            // same index; only a change of box ends an edit.
            if (index !== filled.selected) {
                filled.selected = index;
                saveBox3DEdits();
            }
            // The editor's selection is the viewer's: Delete, Ctrl+D and
            // the rest act on it, as on the photograph; the panel shows it.
            select(chosen);
        },
        mayEdit: () => !inView.readOnly,
        beforeEdit: () => {
            if (filled.item !== inView.editKey) return false;
            catchUp();
            return pushToUndoStack();
        },
        // A drag in the top, side or front view is a finished edit, as a
        // handle drag on the photograph's oriented box is: saved now.
        afterEdit: saveBox3DEdits,
        placedAs: () => (selection.className ? { label: selection.className, task: work.task.key } : null),
        grid: gridWas,
        // On a scene the box tool places through "Add a shape", and a
        // plain click with it selects.
        adds: () => (inView.readOnly ? null : inHand.tool === 'magic' ? 'fitted' : inHand.tool === 'box3d' && !isScene ? 'plain' : null),
        newBox,
        boxViews: {
            top: requireId('box-view-top'),
            side: requireId('box-view-side'),
            front: requireId('box-view-front'),
        },
    });
    setViewer(viewer);
    bindPanel();
    return viewer;
}

/** Put the viewer on screen: it is sized by its stage, which has to be visible first. */
export function startViewer(view: View3D, stage: HTMLElement): void {
    stage.classList.remove('hide');
    view.start();
    setPicked(requireId('grid-btn'), view.gridShown(), 'active');
}

/** Fill the viewer with an image's points and boxes, and only then show it. */
export async function enter3D(name: string, isLatest: IsLatest): Promise<void> {
    const stage = requireId('view3d-stage');
    // Before the viewer is made: left while its points are on their way, there is none to put away.
    const cloud = await fetchCloud(name);
    if (!isLatest()) return;
    const view = await openViewer(stage);
    view.setCloud(cloud);
    showUp(view);
    pushBoxes();
    startViewer(view, stage);
}

/** Take the viewer off the screen, with nothing in it: another image is on its way to it. */
export function hide3D(): void {
    setPicked(requireId('grid-btn'), grid.shown, 'active');
    views.viewer?.stop();
    emptyViewer();
    byId('view3d-stage')?.classList.add('hide');
    byId('view3d-panel')?.classList.add('hide');
}

/** The person is done with 3D: the viewer goes, and what it held of the GPU's memory. */
export function leave3D(): void {
    hide3D();
    if (!views.viewer) return;
    gridWas = views.viewer.gridShown();
    views.viewer.dispose();
    setViewer(null);
}
