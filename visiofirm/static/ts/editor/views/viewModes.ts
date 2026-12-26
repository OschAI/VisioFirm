/**
 * Switching one image between its three representations.
 *
 * The same photograph, shown three ways: as itself, as the depth the model
 * estimated for it, and as that depth lifted into a point cloud you can orbit.
 * The first two are the 2D canvas with a different source; the third is
 * `View3D`, which only loads when it is first asked for -- three.js and a
 * quarter of a million points are not worth paying for on an image someone
 * only wants to draw a rectangle on.
 *
 * A 3D Scene project has only the third: its scenes are point clouds and
 * meshes to begin with (scenes.ts), and the same viewer, panel and saving
 * rules serve it.
 */
import { byId, queryAll, setPicked } from '../../core/dom.js';
import { project, segment } from '../../core/api/paths.js';
import type { IsLatest } from '../../core/latest.js';
import type { Annotation } from '../../core/types.js';
import { notify, notifyError } from '../../ui/tray.js';
import { box3DSaved, markBox3DEdited, saveBox3DEdits } from '../box3dSaves.js';
import { setPicture } from '../state/image.js';
import { setOtherView } from '../state/otherView.js';
import { config, projectName } from '../state/page.js';
import { onSelectionChange, selection } from '../state/selection.js';
import { work } from '../state/task.js';
import { bindPanel, showBox } from './boxPanel.js';
import { depthFor, forgetDepth, loadDepthModels, storedDepth } from './depth.js';
import { bindScenePanel } from './scenePanel.js';
import { isScene, setShownView, shownName, viewChanges, views, type ViewMode } from './state.js';
import { changedElsewhere, enter3D, hide3D, leave3D, pushBoxes } from './viewer.js';

/** The view the annotator picked: each image is shown in it, one without a depth map as its photograph. */
let chosen: ViewMode = 'image';
/** The box selected on the photograph, so a change of selection is noticed. */
let lastSelected: Annotation | null = null;

function setBusy(busy: boolean): void {
    for (const button of queryAll<HTMLButtonElement>('.view-switch-btn[data-view]')) button.disabled = busy;
}

function markActive(active: ViewMode): void {
    for (const button of queryAll<HTMLElement>('.view-switch-btn[data-view]')) {
        setPicked(button, button.dataset.view === active, 'active');
    }
}

/** Which picture the canvas holds, also while the 3D view covers it. */
let onCanvas: 'image' | 'depth' = 'image';

/** The switch and the panel follow the view that shows. */
function showMode(shown: ViewMode): void {
    setShownView(shown);
    // A change of view finishes no edit: what is selected now is what was before.
    lastSelected = selection.annotation;
    markActive(shown);
    // The panel decides what to show from `mode`, which is only now the
    // new one: drawn any earlier, entering 3D hid the panel it opened.
    // The box selected on the photograph stays selected in the cloud.
    showBox(selection.annotation);
}

/**
 * Show one representation. Swapping the canvas image is enough for `depth`:
 * every annotation tool keeps working, because the geometry is the same.
 * Without `estimate`, an image that has no depth map stays the photograph it is.
 */
async function setViewMode(next: ViewMode, estimate = true): Promise<void> {
    const name = shownName();
    if (!name) return;
    const isLatest = viewChanges.begin();
    setBusy(true);
    try {
        if (next !== '3d') {
            leave3D();
            // What the canvas holds until the next picture is in, and if it never comes.
            showMode(onCanvas);
        }
        if (next === 'image') {
            if (onCanvas !== 'image') {
                await swapCanvasImage(`${project(projectName)}/images/${segment(name)}`, isLatest);
            }
        } else {
            if (next === '3d') await loadDepthModels();
            // A new depth map is stored: whoever only looks sees those there are.
            const looksOnly = config.canWrite === false;
            const info = estimate && !looksOnly ? await depthFor(name) : await storedDepth(name);
            if (!isLatest()) return;
            if (!info && estimate) {
                notify({ title: 'This image has no depth map yet', body: 'Someone who can edit the project can estimate it.', tone: 'info' });
            }
            if (!info) {
                // Its photograph stays: there is nothing to show in 3D.
                leave3D();
                return;
            }
            // The colour-mapped preview, not the stored 16-bit PNG: a browser
            // renders that one as a flat grey smear, because the range is
            // linear in metres and nearly all of it goes to the far field.
            if (next === 'depth') await swapCanvasImage(info.preview_url || info.url, isLatest);
            else await enter3D(name, isLatest);
        }
        if (!isLatest()) return;
        if (next !== '3d') onCanvas = next;
        showMode(next);
    } catch (error) {
        if (isLatest()) notifyError('Could not switch view', error, { retry: () => { if (isLatest()) void setViewMode(next, estimate); } });
    } finally {
        if (isLatest()) setBusy(false);
    }
}

/** Point the canvas at a different source without disturbing the viewport. */
function swapCanvasImage(url: string, isLatest: IsLatest): Promise<void> {
    return new Promise((resolve, reject) => {
        const image = new Image();
        image.onload = () => {
            if (isLatest()) setPicture(image);
            resolve();
        };
        image.onerror = () => reject(new Error('The picture could not be read'));
        image.src = url;
    });
}

/** The viewer in place of the canvas, and the panel that follows both. */
function init3DBoxes(): void {
    setOtherView({
        open: () => views.shown === '3d' && views.viewer !== null,
        draw: () => {
            if (changedElsewhere()) markBox3DEdited();
            pushBoxes();
        },
        reset: () => views.viewer?.resetCamera(),
        zoom: (factor) => views.viewer?.zoom(factor),
        toggleGrid: () => views.viewer?.toggleGrid() ?? false,
        letGo: () => views.viewer?.letGo(),
    });
    bindPanel();
    // The panel follows the canvas as well as the viewer, so a box drawn
    // on the photograph is immediately adjustable.
    onSelectionChange((annotation) => {
        // A drag re-selects the box it is dragging on every move; only a
        // different box, or none, means the annotator is done with it. The
        // viewer says itself when that is so in the cloud.
        if (views.shown !== '3d' && annotation !== lastSelected) {
            lastSelected = annotation;
            saveBox3DEdits();
        }
        showBox(annotation);
    });
    // An explicit save covers whatever was pending.
    byId('approve-btn')?.addEventListener('click', box3DSaved);
}

/** The view switch is only on a 3D project's page. */
export function initViewModes(): void {
    if (isScene) bindScenePanel();
    if (work.type.shape === 'box3d') init3DBoxes();
    for (const button of queryAll<HTMLElement>('.view-switch-btn[data-view]')) {
        button.addEventListener('click', () => {
            const next = VIEWS.find((view) => view === button.dataset.view);
            if (!next) return;
            chosen = next;
            if (next !== views.shown) void setViewMode(next);
        });
    }
}

const VIEWS: readonly ViewMode[] = ['image', 'depth', '3d'];

/** Whether the canvas holds the depth picture of the image in view, not its photograph. */
export const showsDepth = (): boolean => onCanvas === 'depth';

/** Another image was opened, its photograph on the canvas: show it in the view the annotator picked. */
export function enterChosenView(): void {
    // Only the photographs of a project with 3D boxes have other views.
    if (!byId('view-switch')) return;
    // What was on its way for the last image is not for this one.
    viewChanges.begin();
    forgetDepth();
    // Walking through the images in 3D keeps the viewer for the next.
    if (chosen === '3d') hide3D();
    else leave3D();
    onCanvas = 'image';
    setBusy(false);
    showMode('image');
    if (chosen !== 'image') void setViewMode(chosen, false);
}
