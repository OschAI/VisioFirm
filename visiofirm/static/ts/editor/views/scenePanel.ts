/** The panel of a 3D scene: adding and fitting boxes, how its points look, and which way is up. */
import { api } from '../../core/api.js';
import { initPopover, requireId } from '../../core/dom.js';
import type { SceneInfo, SceneUp } from '../../core/types.js';
import type { SceneFrame } from '../../scene3d/level.js';
import type { ColourMode } from '../../scene3d/pointLayer.js';
import { asPixels, bindSlider } from '../../ui/slider.js';
import { inView } from '../state/image.js';
import { projectName } from '../state/page.js';
import { selection } from '../state/selection.js';
import { applyToSelected, showBox } from './boxPanel.js';
import { reasonOf, sceneNote, shapeFor } from './newBox.js';
import { setScene, shownName, views } from './state.js';
import { showUp } from './viewer.js';

const UPS: readonly SceneUp[] = ['auto', '+z', '+y', '-y', 'flip'];
const COLOURS: readonly ColourMode[] = ['rgb', 'height', 'intensity'];

/** Where a ready scene's points sit in its file, and how its view is levelled. */
export function sceneFrame(info: SceneInfo): SceneFrame {
    return { origin: info.origin ?? [0, 0, 0], rotation: info.rotation ?? [1, 0, 0, 0, 1, 0, 0, 0, 1] };
}

export function showSceneInfo(info: SceneInfo): void {
    const parts = [`${info.points.toLocaleString()} points`];
    if (info.faces) parts.push(`${info.faces.toLocaleString()} triangles`);
    parts.push(info.up_axis === 'levelled' ? 'levelled on its floor' : `${info.up_axis} up`);
    requireId('scene-info').textContent = parts.join(' \u00b7 ');
    requireId<HTMLOptionElement>('scene-colour-rgb').disabled = !info.colour;
    requireId<HTMLOptionElement>('scene-colour-intensity').disabled = !info.intensity;
}

/** Fit the selected box to the object it stands on. */
async function fitSelected(): Promise<void> {
    const box = selection.annotation?.box3d;
    if (!box || !views.viewer) return;
    const item = inView.editKey;
    sceneNote('');
    try {
        const fitted = await api.scenes.fitBox(projectName, shownName(), box);
        // Fitted to that box: another may be selected by now, or it was moved.
        if (selection.annotation?.box3d === box) applyToSelected(() => fitted);
    } catch (error) {
        if (inView.editKey === item) sceneNote(reasonOf(error));
    }
}

/** Turn the scene the way up that is picked. */
async function reorient(): Promise<void> {
    const name = shownName();
    const picked = requireId<HTMLSelectElement>('scene-up').value;
    const up = UPS.find((one) => one === picked) ?? 'auto';
    sceneNote('');
    try {
        const info = await api.scenes.setUp(projectName, name, up);
        if (name !== shownName() || !views.viewer) return;
        setScene(info);
        showSceneInfo(info);
        views.viewer.stand(sceneFrame(info).rotation);
        showUp(views.viewer);
        // The angles shown are on the level, which has just changed.
        showBox(selection.annotation);
    } catch (error) {
        if (name === shownName()) sceneNote(reasonOf(error));
    }
}

export function bindScenePanel(): void {
    // The box tool's flyout: "Add a shape" carries a box under the pointer
    // until a click puts it down.
    const closeFlyout = initPopover(requireId('box3d-flyout'));
    requireId('box3d-add').addEventListener('click', () => {
        closeFlyout();
        sceneNote('');
        if (!views.viewer || !views.scene) {
            sceneNote('The scene is still loading.');
            return;
        }
        if (!selection.className) {
            sceneNote('Choose a class to add a box in.');
            return;
        }
        views.viewer.startAdding(shapeFor(selection.className, [0, 0, 0]), selection.className);
    });
    const size = requireId<HTMLInputElement>('scene-point-size');
    bindSlider(size, requireId('scene-point-size-value'), asPixels);
    size.addEventListener('input', () => views.viewer?.setPointSize(Number(size.value)));
    const colour = requireId<HTMLSelectElement>('scene-colour');
    colour.addEventListener('change', () => {
        views.viewer?.setColourMode(COLOURS.find((one) => one === colour.value) ?? 'rgb');
    });
    requireId('box3d-fit').addEventListener('click', () => void fitSelected());
    requireId('scene-reorient').addEventListener('click', () => void reorient());
}
