/** The selected 3D box's numbers, in the panel beside the cloud and the strip on the photograph, and the keys that move it. */
import { byId, queryAll } from '../../core/dom.js';
import type { Annotation, Box3D } from '../../core/types.js';
import { axisDirection, fieldOf, withField, type Box3DField, type HandleAxis } from '../../scene3d/camera.js';
import type { BoxAngles } from '../../scene3d/level.js';
import { setStepper } from '../../ui/stepper.js';
import { adopt, pushToUndoStack } from '../annotations.js';
import { markBox3DEdited, saveBox3DEdits } from '../box3dSaves.js';
import { inView, setAnnotations } from '../state/image.js';
import { shownOtherView } from '../state/otherView.js';
import { selection } from '../state/selection.js';
import { initPanelPlace } from './panelPlace.js';
import { isScene, views } from './state.js';

/** A key moves a box this share of its own size, at least 5 mm; Shift, five times as far. */
const NUDGE_SHARE = 0.02;
const NUDGE_MIN = 0.005;
/** A key turns a box by this many degrees; Shift, five times as far. */
const TURN_DEGREES = 1;
const COARSE = 5;

const FIELDS: Array<[Box3DField, string]> = [
    ['length', 'box3d-length'], ['width', 'box3d-width'], ['height', 'box3d-height'],
    ['cx', 'box3d-cx'], ['cy', 'box3d-cy'], ['cz', 'box3d-cz'],
];

type Angle = 'yaw' | 'pitch' | 'roll';
/** Stored in radians, shown and typed in degrees: nobody thinks in radians. */
const ANGLES: readonly Angle[] = ['yaw', 'pitch', 'roll'];
const toDegrees = (radians: number): number => (radians * 180) / Math.PI;
const toRadians = (degrees: number): number => (degrees * Math.PI) / 180;

/** An angle folded into (-180, 180], so ten turns read as the turn they are. */
function wrapDegrees(degrees: number): number {
    const folded = ((degrees + 180) % 360 + 360) % 360 - 180;
    return folded === -180 ? 180 : folded;
}

/**
 * A box's angles as the panel shows them: on a scene's level, so yaw turns
 * it about the vertical whichever way up the file is. On a photograph the
 * stored ones, in the camera frame, as its photograph and exports read them.
 */
function anglesOf(box: Box3D): BoxAngles {
    return views.viewer && isScene ? views.viewer.levelledAngles(box) : { yaw: box.yaw, pitch: box.pitch ?? 0, roll: box.roll ?? 0 };
}

/** `box` with one of its panel angles set. */
function withAngle(box: Box3D, angle: Angle, radians: number): Box3D {
    const angles = { ...anglesOf(box), [angle]: radians };
    return views.viewer && isScene ? views.viewer.withLevelledAngles(box, angles) : { ...box, ...angles };
}

/** Show a box's numbers; null for no box selected. */
function showPanel(box: Box3D | null, label: string): void {
    const panel = byId('view3d-panel');
    const chip = byId('view3d-label');
    if (!panel || !chip) return;
    // The cloud is the panel's home. On the photograph the box is adjusted
    // by its own handles instead: the panel is 268px of controls over a
    // canvas the annotator is trying to click small targets on, and whichever
    // way it was placed it swallowed the clicks meant for the box.
    panel.classList.toggle('hide', views.shown !== '3d');
    // With no box there are no numbers: the panel leaves the room to the scene.
    for (const section of queryAll('.view3d-numbers', panel)) section.hidden = box === null;
    chip.textContent = box ? label : 'none selected';
    chip.classList.toggle('is-empty', box === null);
    for (const [field, id] of FIELDS) showNumber(id, box ? Number(fieldOf(box, field).toFixed(3)) : null);
    const angles = box ? anglesOf(box) : null;
    for (const angle of ANGLES) {
        const shown = angles ? Number(wrapDegrees(toDegrees(angles[angle])).toFixed(1)) : 0;
        showNumber(`box3d-${angle}`, box ? shown : null);
        for (const value of queryAll<HTMLElement>(`.box3d-rotate-value[data-angle="${angle}"]`)) {
            value.textContent = `${shown}\u00b0`;
        }
    }
    for (const button of queryAll<HTMLButtonElement>('[data-rotate]')) button.disabled = box === null || inView.readOnly;
    const remove = byId<HTMLButtonElement>('box3d-delete');
    if (remove) remove.disabled = box === null || inView.readOnly;
    // The photograph gets the rotation strip only: the full panel covered the
    // box's own handles there.
    byId('box3d-rotate-bar')?.classList.toggle('hide', views.shown === '3d' || box === null || inView.readOnly);
}

/** One of the numbers; without a box it is empty, and it is typed in only where the box may be changed. */
function showNumber(id: string, value: number | null): void {
    const input = byId<HTMLInputElement>(id);
    if (!input) return;
    input.disabled = value === null || inView.readOnly;
    setStepper(input, value ?? '');
}

/** Show an annotation's box in the panel; null, or one that is no 3D box, for none. */
export function showBox(annotation: Annotation | null): void {
    showPanel(annotation?.box3d ?? null, annotation?.label ?? '');
}

/**
 * Apply a change to whichever box is selected, in whichever view.
 *
 * The viewer owns the box while it is open, because it is also drawing it;
 * on the photograph there is no viewer and the annotation is edited directly.
 */
export function applyToSelected(edit: (box: Box3D) => Box3D): void {
    shownOtherView()?.draw();
    const chosen = selection.annotation;
    if (!chosen?.box3d || !pushToUndoStack()) return;
    if (views.shown === '3d' && views.viewer) {
        views.viewer.boxes.update(edit);
        return;
    }
    adopt(chosen);
    chosen.box3d = edit(chosen.box3d);
    showBox(chosen);
    markBox3DEdited();
}

/** Delete the selected box from the panel. */
function deleteBox(): void {
    shownOtherView()?.draw();
    if (views.shown === '3d' && views.viewer) {
        views.viewer.boxes.removeSelected();
        saveBox3DEdits();
        return;
    }
    const chosen = selection.annotation;
    if (!chosen || !pushToUndoStack()) return;
    setAnnotations(inView.annotations.filter((a) => a !== chosen));
    showBox(null);
    // Deleting is an action complete in itself, so it saves straight away.
    markBox3DEdited();
    saveBox3DEdits();
}

let panelBound = false;

export function bindPanel(): void {
    // Bound once. The 3D viewer binds it on first open and a 3D project binds
    // it at start-up; twice would apply every edit twice.
    if (panelBound) return;
    panelBound = true;
    initPanelPlace();
    for (const [field, id] of FIELDS) {
        const input = byId<HTMLInputElement>(id);
        input?.addEventListener('change', () => {
            const value = Number(input.value);
            if (Number.isFinite(value)) applyToSelected(box => withField(box, field, value));
        });
    }
    byId('box3d-delete')?.addEventListener('click', deleteBox);
    for (const angle of ANGLES) {
        const input = byId<HTMLInputElement>(`box3d-${angle}`);
        input?.addEventListener('change', () => {
            const value = Number(input.value);
            if (input.value !== '' && Number.isFinite(value)) {
                applyToSelected(box => withAngle(box, angle, toRadians(value)));
            }
        });
    }
    // Turning by hand: a single view does not measure orientation, so it is
    // nudged until the wireframe sits on the object. Shift on the strip's
    // buttons is the fine step.
    for (const button of queryAll<HTMLButtonElement>('[data-rotate]')) {
        button.addEventListener('click', (event) => {
            const angle = ANGLES.find((one) => one === button.dataset.rotate);
            const fine = event.shiftKey && button.dataset.fine;
            const degrees = Number(fine || button.dataset.step);
            if (!angle || !Number.isFinite(degrees)) return;
            applyToSelected(box => withAngle(box, angle, anglesOf(box)[angle] + toRadians(degrees)));
        });
    }
}

/**
 * Move the selected 3D box with an arrow key, along its own axes: left and
 * right across it, up and down along it, or with `vertical` up and down.
 */
export type Direction = 'left' | 'right' | 'up' | 'down';

export function nudgeBox3D(direction: Direction, vertical: boolean): void {
    const box = selection.annotation?.box3d;
    if (!box) return;
    const moves: Partial<Record<Direction, [HandleAxis, number]>> = vertical
        ? { up: ['height', -1], down: ['height', 1] }
        : { left: ['width', -1], right: ['width', 1], up: ['length', 1], down: ['length', -1] };
    const move = moves[direction];
    if (!move) return;
    const [axis, sign] = move;
    const step = Math.max(NUDGE_MIN, box[axis] * NUDGE_SHARE) * sign;
    const [x, y, z] = axisDirection(box, axis);
    applyToSelected(current => ({ ...current, cx: current.cx + x * step, cy: current.cy + y * step, cz: current.cz + z * step }));
}

/** Turn the selected 3D box about the vertical by a degree, `sign` saying which way; five with `coarse`. */
export function turnBox3D(sign: number, coarse: boolean): void {
    if (!selection.annotation?.box3d) return;
    const degrees = sign * TURN_DEGREES * (coarse ? COARSE : 1);
    applyToSelected(box => withAngle(box, 'yaw', anglesOf(box).yaw + toRadians(degrees)));
}
