/** The 3D box a click puts down, or "Add a shape" carries under the pointer. */
import { api } from '../../core/api.js';
import { byId } from '../../core/dom.js';
import type { Box3D } from '../../core/types.js';
import type { Vec3 } from '../../scene3d/sceneFile.js';
import { inView } from '../state/image.js';
import { projectName } from '../state/page.js';
import { selection } from '../state/selection.js';
import { isScene, shownName, views } from './state.js';

/** What a box placed on a photograph's cloud measures, before the annotator adjusts it: a car. */
const DEFAULT_EXTENT = { length: 4.0, width: 1.8, height: 1.5 };

/** Say something in the scene's panel; nothing takes back what was said. */
export function sceneNote(message: string): void {
    const note = byId('scene-note');
    if (note) note.textContent = message;
}

/** What went wrong, in words. */
export const reasonOf = (error: unknown): string => (error instanceof Error ? error.message : String(error));

/**
 * The box a click on the cloud makes. On a scene, `fitted` fits it to the
 * object clicked; otherwise it is a plain box to size by hand: a car on a
 * photograph's street, a twentieth of the scene across in a scene.
 */
export async function newBox(at: Vec3, fitted: boolean): Promise<Box3D | null> {
    const placed = { cx: at[0], cy: at[1], cz: at[2], yaw: 0, pitch: 0, roll: 0 };
    if (!isScene) return { ...placed, ...DEFAULT_EXTENT };
    sceneNote('');
    if (fitted) {
        const item = inView.editKey;
        try {
            const box = await api.scenes.clickBox(projectName, shownName(), at);
            // Fitted in the scene clicked: another may be in view by now.
            return inView.editKey === item ? box : null;
        } catch (error) {
            if (inView.editKey === item) sceneNote(reasonOf(error));
            return null;
        }
    }
    return shapeFor(selection.className ?? '', at);
}

/**
 * The box "Add a shape" and the scene's plain box start as, at `at`: the size
 * of the class's last box in the scene, or a twentieth of the scene across,
 * standing upright on its floor however the file is turned.
 */
export function shapeFor(label: string, at: Vec3): Box3D {
    const last = inView.annotations.filter((a) => a.label === label && a.box3d).at(-1)?.box3d;
    const low = views.scene?.bounds_min ?? [0, 0, 0];
    const high = views.scene?.bounds_max ?? [1, 1, 1];
    const side = Math.min(4, Math.max(0.1, Math.hypot(high[0] - low[0], high[1] - low[1], high[2] - low[2]) / 20));
    const upright = {
        cx: at[0], cy: at[1], cz: at[2], yaw: 0, pitch: 0, roll: 0,
        length: last?.length ?? side, width: last?.width ?? side, height: last?.height ?? side,
    };
    return views.viewer ? views.viewer.withLevelledAngles(upright, { yaw: 0, pitch: 0, roll: 0 }) : upright;
}
