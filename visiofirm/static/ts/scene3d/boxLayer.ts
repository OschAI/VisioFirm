/** The 3D boxes as they are drawn among the points, and which of them the pointer is on. */
import {
    BoxGeometry, DoubleSide, EdgesGeometry, LineBasicMaterial, LineDashedMaterial, LineSegments, Mesh, MeshBasicMaterial,
    Object3D, type Raycaster,
} from 'three';
import type { Box3DShape } from '../core/annotypes/shapes.js';
import { getResolvedClassStyle } from '../core/annotypes/styles.js';
import type { Box3D } from '../core/types.js';
import { orientation } from './boxInSpace.js';
import { release } from './gpu.js';

/**
 * A box is drawn in its class's colour, the same one the class list and the
 * photograph use, so a car is the same colour in every view. What a colour
 * cannot say is carried by the line instead: predictions are dashed, as on
 * the photograph, and the selected box gets a white outline just outside it.
 */
const SELECTED_OUTLINE = 0xffffff;
/** How much larger the selection outline is than the box, as a fraction. */
const OUTLINE_GROWTH = 0.04;

export function boxWireframe(box: Box3D, colour: string | number, dashed = false, grow = 0): LineSegments {
    const scale = 1 + grow;
    const geometry = new EdgesGeometry(
        new BoxGeometry(box.width * scale, box.height * scale, box.length * scale),
    );
    // A dash's length is in metres; a tenth of the box's smallest side keeps
    // a few dashes on every edge however large or small the box is.
    const dash = Math.max(0.03, Math.min(box.width, box.height, box.length) / 10);
    // Drawn over the points rather than among them: a box's edges lie on its
    // object's surface, and a dense scan would otherwise hide all of them.
    const material = dashed
        ? new LineDashedMaterial({ color: colour, dashSize: dash, gapSize: dash * 0.7, depthTest: false })
        : new LineBasicMaterial({ color: colour, depthTest: false });
    const mesh = new LineSegments(geometry, material);
    mesh.renderOrder = 1;
    if (dashed) mesh.computeLineDistances();
    mesh.position.set(box.cx, box.cy, box.cz);
    mesh.quaternion.copy(orientation(box));
    return mesh;
}

/**
 * The box's faces, tinted in its class colour.
 *
 * Seen from either side, and not written to the depth buffer: the cloud
 * behind it stays visible through it, and two boxes overlapping do not cut
 * holes in each other. It is also the box's hit target, drawn or not, so a
 * click anywhere on a box selects it rather than only a click near an edge.
 */
export function boxFill(box: Box3D, colour: string, opacity: number): Mesh {
    const mesh = new Mesh(
        new BoxGeometry(box.width, box.height, box.length),
        new MeshBasicMaterial({
            color: colour, transparent: true, opacity: Math.min(1, opacity * 1.5),
            depthWrite: false, side: DoubleSide,
        }),
    );
    mesh.position.set(box.cx, box.cy, box.cz);
    mesh.quaternion.copy(orientation(box));
    return mesh;
}

interface DrawnBox {
    whole: Object3D;
    /** Its faces: what a click is tested against. */
    target: Mesh;
}

function drawBox({ box3d, label, isPreannotation }: Box3DShape, selected: boolean): DrawnBox {
    const style = getResolvedClassStyle(label);
    // Predictions at half strength, as on the photograph.
    const target = boxFill(box3d, style.fillColor, style.fillOpacity * (isPreannotation ? 0.5 : 1));
    // Hidden in outline mode, and still hit: rays ignore visibility.
    target.visible = style.renderMode !== 'outline';
    const whole = new Object3D();
    whole.add(target, boxWireframe(box3d, style.strokeColor, isPreannotation));
    if (selected) whole.add(boxWireframe(box3d, SELECTED_OUTLINE, false, OUTLINE_GROWTH));
    return { whole, target };
}

export class BoxLayer {
    readonly object = new Object3D();
    /** Each box's drawing, by box. */
    private drawn: DrawnBox[] = [];
    /** What the boxes looked like when they were drawn. */
    private looks = '';

    /** Draw the boxes again if one looks different, and say whether: the editor shows them with every frame of its canvas. */
    show(boxes: readonly Box3DShape[], selected: number): boolean {
        const looks = JSON.stringify([selected, boxes.map(({ box3d, label, isPreannotation }) =>
            [box3d, isPreannotation, getResolvedClassStyle(label)])]);
        if (looks === this.looks) return false;
        this.clear();
        this.looks = looks;
        this.drawn = boxes.map((box, index) => drawBox(box, index === selected));
        for (const { whole } of this.drawn) this.object.add(whole);
        return true;
    }

    /** Draw the selected box again, alone: a drag changes it at every move. */
    reshape(box: Box3DShape, index: number): void {
        const before = this.drawn[index]?.whole;
        if (before) {
            release(before);
            this.object.remove(before);
        }
        const now = drawBox(box, true);
        this.drawn[index] = now;
        this.object.add(now.whole);
        this.looks = '';
    }

    /**
     * The box the aimed ray first enters, or -1. Its faces, not its outline:
     * three.js tests lines within a fixed world distance, a metre by default,
     * so the edge of a box beside the one clicked could win.
     */
    under(ray: Raycaster): number {
        const hit = ray.intersectObjects(this.drawn.map(({ target }) => target), false)[0];
        return hit ? this.drawn.findIndex(({ target }) => target === hit.object) : -1;
    }

    clear(): void {
        release(this.object);
        this.object.clear();
        this.drawn = [];
        this.looks = '';
    }
}
