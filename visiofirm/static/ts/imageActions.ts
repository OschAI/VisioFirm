/**
 * What each action of the shortcut list does in the image editor, and the
 * keys that depend on what is in hand: the pose or shape being drawn, the
 * classes, an attribute, an item field, a task.
 */
import { initActions, isPressable, type Handler, type Handlers, type KeyLayer } from './actions.js';
import { deleteSelected, duplicateSelected, pushToUndoStack, redo, redoable, scaleAnnotation, undo, undoable } from './annotationCore.js';
import { commitPolygon, commitPolyline, startRotating } from './annotationInteraction.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { updateKeypointsBox } from './annotypes/keypoints.js';
import { updatePolylineBox } from './annotypes/polyline.js';
import type { Tool } from './annotypes/registry.js';
import { attributeModeKeys, hasObjects, toggleAttributeMode } from './imageAttributes.js';
import { requireId } from './dom.js';
import { switchTask } from './editorTasks.js';
import { imageFieldKeys } from './fieldPanel.js';
import {
    activeTask, activeType, annotations, classColors, clipboardImageResolution, currentAnnotation, currentImage,
    readOnly, selectedAnnotation, selectedPointIndex, setAnnotations,
    setClipboardImageResolution, setIsRotating, setSelectedAnnotation, setSelectedPointIndex, tasks,
    viewport,
} from './globals.js';
import { openGuide } from './guide.js';
import { canStepImage, stepImage } from './imageBrowser.js';
import { isPlacingKeypoints, isPoseStarted, keypointsKeys, skipKeypoint, toggleOccluded } from './keypointsTool.js';
import { resizeBrush } from './maskEditor.js';
import { attributeKeys } from './objectPanel.js';
import { canReorderSelected, reorderSelected } from './ocrPanel.js';
import { openPalette, type Command } from './palette.js';
import { initShortcutsHelp, toggleShortcutsHelp } from './shortcutsHelp.js';
import { togglePanel } from './sidePanel.js';
import type { Annotation } from './types.js';
import { notifyError } from './ui/tray.js';
import { nudgeBox3D, turnBox3D, type Direction } from './viewModes.js';

interface ImageClasses {
    /** The class a key press picks. */
    classFor(combo: string): string | undefined;
    keyFor(name: string): string | undefined;
    pick(name: string): void;
}

const press = (id: string): void => requireId(id).click();

function tool(name: Tool): Handler {
    return {
        run: () => press(`${name}-mode`),
        when: () => activeType.tools.includes(name) && isPressable(`${name}-mode`),
    };
}

/** An action that is a button of the page. */
const button = (id: string): Handler => ({ run: () => press(id), when: () => isPressable(id) });

function pane(name: string): Handler {
    const button = document.querySelector<HTMLElement>(`.ma-rail-btn[data-pane="${name}"]`);
    return { run: () => button?.click(), when: () => button !== null && !button.hidden };
}

async function copySelected(): Promise<void> {
    if (!selectedAnnotation) return;
    const text = JSON.stringify(selectedAnnotation);
    // A 3D box is in metres and a scene has no picture: there is nothing to scale by.
    const size = currentImage ? { width: currentImage.width, height: currentImage.height } : null;
    try {
        await navigator.clipboard.writeText(text);
        if (size) setClipboardImageResolution(size);
    } catch (error) {
        notifyError('Could not copy the annotation', error);
    }
}

/** The annotation on the clipboard, or null when it holds something else. */
function parseCopied(text: string): Annotation | null {
    try {
        const copied = JSON.parse(text) as Annotation | null;
        return copied?.type ? copied : null;
    } catch {
        return null;
    }
}

async function paste(): Promise<void> {
    let text: string;
    try {
        text = await navigator.clipboard.readText();
    } catch (error) {
        notifyError('Could not read the clipboard', error);
        return;
    }
    const copied = parseCopied(text);
    if (!copied || !pushToUndoStack()) return;
    // A 3D box is pasted where it was: its metres mean the same in any scene.
    const pasted = copied.type === 'box3d' ? copied : scaleAnnotation(copied, clipboardImageResolution, currentImage);
    if (pasted.type !== 'box3d') {
        pasted.x += 10;
        pasted.y += 10;
    }
    // The copy may come from another project: it answers the task in hand here.
    pasted.task = activeTask?.key;
    setAnnotations([...annotations, pasted]);
    setSelectedAnnotation(pasted);
    drawImage();
}

const STEP: Record<Direction, [number, number]> = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] };

/** Move the selected object by one screen pixel (a 3D box along its own axes, in metres). */
function nudge(direction: Direction): void {
    const selected = selectedAnnotation;
    if (!selected) return;
    if (selected.type === 'box3d') {
        nudgeBox3D(direction, false);
        return;
    }
    if (!pushToUndoStack()) return;
    const dx = STEP[direction][0] / viewport.zoom;
    const dy = STEP[direction][1] / viewport.zoom;
    const moved: Annotation = { ...selected };
    if (moved.type === 'rect' || moved.type === 'obbox') {
        moved.x += dx;
        moved.y += dy;
    } else if (moved.type === 'keypoints' && moved.keypoints) {
        // The joint picked, or the whole pose.
        moved.keypoints = moved.keypoints.map(([x, y, v], index) =>
            v === 0 || (selectedPointIndex >= 0 && index !== selectedPointIndex) ? [x, y, v] : [x + dx, y + dy, v]);
        updateKeypointsBox(moved);
    } else if (moved.points) {
        moved.points = moved.points.map((p) => ({ x: p.x + dx, y: p.y + dy }));
        if (moved.type === 'polyline') updatePolylineBox(moved);
        if (moved.type === 'point') Object.assign(moved, moved.points[0]);
    }
    setAnnotations(annotations.map((a) => (a === selected ? moved : a)));
    setSelectedAnnotation(moved);
    drawImage();
}

const onObject = (run: () => void): Handler => ({ run, when: () => selectedAnnotation !== null });
const onBox3D = (run: () => void): Handler => ({ run, repeats: true, when: () => selectedAnnotation?.type === 'box3d' });

function handlers(commands: () => Command[]): Handlers {
    const brush = (delta: number): Handler => ({
        repeats: true,
        run: () => {
            resizeBrush(delta);
            drawImage();
        },
    });
    const nudges = Object.fromEntries((Object.keys(STEP) as Direction[]).map((direction) => [
        `object.nudge_${direction}`, { ...onObject(() => nudge(direction)), repeats: true },
    ]));
    return {
        'palette.open': () => void openPalette(commands()),
        'help.open': toggleShortcutsHelp,
        'guide.open': () => void openGuide(),
        'image.approve': button('approve-btn'),
        'classes.search': () => requireId('class-search-input').focus(),
        'image.previous': { run: () => stepImage(-1), repeats: true, when: () => canStepImage(-1) },
        'image.next': { run: () => stepImage(1), repeats: true, when: () => canStepImage(1) },
        'image.browse': button('viewport-btn-annotation'),
        'keypoints.occluded': { run: toggleOccluded, when: isPlacingKeypoints },
        'keypoints.skip': { run: skipKeypoint, when: isPoseStarted },
        'edit.undo': { run: undo, repeats: true, when: undoable },
        'edit.redo': { run: redo, repeats: true, when: redoable },
        'history.open': pane('history'),
        'edit.delete': onObject(() => void deleteSelected()),
        'edit.duplicate': onObject(duplicateSelected),
        'edit.copy': onObject(() => void copySelected()),
        'edit.paste': () => void paste(),
        'edit.deselect': onObject(() => {
            setSelectedAnnotation(null);
            setSelectedPointIndex(-1);
            drawImage();
        }),
        'attributes.mode': { run: toggleAttributeMode, when: hasObjects },
        ...nudges,
        'object.rotate': {
            run: () => {
                startRotating();
                drawImage();
            },
            release: () => {
                setIsRotating(false);
                drawImage();
            },
            when: () => activeType.rotates && (selectedAnnotation?.type === 'rect' || selectedAnnotation?.type === 'obbox'),
        },
        'tool.select': button('select-mode'),
        'tool.rect': tool('rect'),
        'tool.text_box': tool('rect'),
        'tool.polygon': tool('polygon'),
        'tool.magic': tool('magic'),
        'tool.keypoints': tool('keypoints'),
        'tool.polyline': tool('polyline'),
        'tool.point': tool('point'),
        'tool.order': tool('order'),
        'tool.brush': tool('brush'),
        'tool.eraser': tool('eraser'),
        'tool.fill': tool('fill'),
        'brush.smaller': brush(-0.05),
        'brush.larger': brush(0.05),
        'tool.box3d': tool('box3d'),
        'text.earlier': { run: () => reorder(-1), when: () => canReorderSelected(-1) },
        'text.later': { run: () => reorder(1), when: () => canReorderSelected(1) },
        'box3d.raise': onBox3D(() => nudgeBox3D('up', true)),
        'box3d.lower': onBox3D(() => nudgeBox3D('down', true)),
        'box3d.turn_left': onBox3D(() => turnBox3D(-1, false)),
        'box3d.turn_right': onBox3D(() => turnBox3D(1, false)),
        'box3d.turn_left_5': onBox3D(() => turnBox3D(-1, true)),
        'box3d.turn_right_5': onBox3D(() => turnBox3D(1, true)),
        'view.reset': resetView,
        'view.grid': button('grid-btn'),
        'view.zoom_in': { ...button('zoom-in-btn'), repeats: true },
        'view.zoom_out': { ...button('zoom-out-btn'), repeats: true },
        'panel.fold': togglePanel,
        'panel.object': pane('object'),
        'panel.info': pane('info'),
        'panel.fields': pane('fields'),
        'panel.comments': pane('comments'),
        'panel.text': pane('text'),
    };
}

function reorder(step: number): void {
    if (reorderSelected(step)) setSelectedPointIndex(-1);
}

/** Esc closes the shape being drawn; Enter finishes a polyline. */
const drawingKeys: KeyLayer = (combo) => {
    if (!currentAnnotation || (combo !== 'esc' && combo !== 'enter')) return false;
    if (currentAnnotation.type === 'polyline') commitPolyline();
    else if (combo === 'esc') commitPolygon();
    else return false;
    return true;
};

const taskKeys: KeyLayer = (combo) => {
    const digit = /^alt\+([1-9])$/.exec(combo)?.[1];
    const task = digit ? tasks[Number(digit) - 1] : undefined;
    if (!task || tasks.length < 2) return false;
    switchTask(task);
    return true;
};

/** Connect the image editor to the shortcut list; `classes` is the active task's class bar. */
export function initImageActions(classes: ImageClasses): void {
    /** Someone else's annotation is looked at, not changed. */
    const editing = (layer: KeyLayer): KeyLayer => (combo, event) => !readOnly && layer(combo, event);
    const classKeys: KeyLayer = (combo) => {
        const name = classes.classFor(combo);
        if (name === undefined) return false;
        classes.pick(name);
        return true;
    };
    const commands = (): Command[] => [
        ...Object.entries(classColors).map(([name, colour]) => ({
            label: name, group: 'Class', colour, key: classes.keyFor(name),
            blocked: readOnly ? 'This annotation is read-only' : undefined,
            run: () => classes.pick(name),
        })),
        ...(tasks.length > 1 ? tasks.map((task, index) => ({
            label: `Switch to ${task.name}`, group: 'Task', key: index < 9 ? `alt+${index + 1}` : undefined,
            run: () => switchTask(task),
        })) : []),
    ];
    initActions({
        editor: 'image',
        types: () => [activeType.key],
        active: () => requireId('annotation-view').classList.contains('show'),
        readOnly: () => readOnly,
        // What is being drawn comes before everything: its Esc ends it, not the mode around it.
        layers: [editing(keypointsKeys), editing(drawingKeys), editing(attributeModeKeys), editing(classKeys),
                 editing(attributeKeys), imageFieldKeys, taskKeys],
        handlers: handlers(commands),
        absent: () => (tasks.length > 1 ? [] : ['tasks.digit']),
    });
    initShortcutsHelp();
}
