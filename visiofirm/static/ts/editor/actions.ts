/**
 * What each action of the shortcut list does in the image editor, and the
 * keys that depend on what is in hand: the pose or shape being drawn, the
 * classes, an attribute, an item field, a task.
 */
import { initActions, isPressable, type Handler, type Handlers, type KeyLayer } from '../ui/keyboard/actions.js';
import { duplicateSelected, pushToUndoStack, redo, redoable } from './annotations.js';
import { copySelected, paste } from './clipboard.js';
import { startRotating, stopRotating } from './interaction.js';
import { drawing } from './tools/draft.js';
import { commitPolygon, commitPolyline } from './tools/drawPath.js';
import { canUndoLast, deletePicked, undoLast } from './tools/points.js';
import { resetView } from './drawing.js';
import { isBox } from '../core/annotypes/shapes.js';
import { updateKeypointsBox } from '../core/annotypes/keypoints.js';
import { updatePolylineBox } from '../core/annotypes/polyline.js';
import type { Tool } from '../core/annotypes/registry.js';
import { attributeModeKeys, hasObjects, toggleAttributeMode } from './attributeMode.js';
import { queryAll, requireId } from '../core/dom.js';
import { switchTask } from './taskSwitcher.js';
import { imageFieldKeys } from './panels/fields.js';
import { inView, setAnnotations } from './state/image.js';
import { tasks } from './state/page.js';
import { select, selectPoint, selection } from './state/selection.js';
import { work } from './state/task.js';
import { inHand } from './state/tool.js';
import { viewport } from './state/view.js';
import { openGuide } from './shared/guide.js';
import { onTap } from './shared/panning.js';
import { canStepImage, stepImage } from '../project/browser/opening.js';
import { isPlacingKeypoints, isPoseStarted, keypointsKeys, skipKeypoint, toggleOccluded } from './tools/keypoints.js';
import { resizeBrush } from './tools/mask.js';
import { attributeKeys } from './panels/object.js';
import { canReorderSelected, reorderSelected } from './panels/ocr.js';
import { barCommands, chooseCommand, openPalette, type Command } from '../ui/keyboard/palette.js';
import { succeed } from '../core/annotypes/identity.js';
import { initShortcutsHelp, toggleShortcutsHelp } from '../ui/keyboard/shortcutsHelp.js';
import { acceptSuggestion, canGoToSuggestion, chosenSuggestion, nextSuggestion, rejectSuggestion } from './suggestions.js';
import { togglePanel } from './panels/side.js';
import type { Annotation } from '../core/types.js';
import { nudgeBox3D, turnBox3D, type Direction } from './views/boxPanel.js';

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
        when: () => work.type.tools.includes(name) && isPressable(`${name}-mode`),
    };
}

/** An action that is a button of the page. */
const button = (id: string): Handler => ({ run: () => press(id), when: () => isPressable(id) });

function pane(name: string): Handler {
    const button = document.querySelector<HTMLElement>(`.ma-rail-btn[data-pane="${name}"]`);
    return { run: () => button?.click(), when: () => button !== null && !button.hidden };
}

const DIRECTIONS: readonly Direction[] = ['left', 'right', 'up', 'down'];
const STEP: Record<Direction, [number, number]> = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] };

/** Move the selected object by one screen pixel (a 3D box along its own axes, in metres). */
function nudge(direction: Direction): void {
    const selected = selection.annotation;
    if (!selected) return;
    if (selected.type === 'box3d') {
        nudgeBox3D(direction, false);
        return;
    }
    if (!pushToUndoStack()) return;
    const dx = STEP[direction][0] / viewport.zoom;
    const dy = STEP[direction][1] / viewport.zoom;
    const moved: Annotation = { ...selected };
    if (isBox(moved)) {
        moved.x += dx;
        moved.y += dy;
    } else if (moved.type === 'keypoints' && moved.keypoints) {
        // The joint picked, or the whole pose.
        moved.keypoints = moved.keypoints.map(([x, y, v], index) =>
            v === 0 || (selection.point >= 0 && index !== selection.point) ? [x, y, v] : [x + dx, y + dy, v]);
        updateKeypointsBox(moved);
    } else if (moved.points) {
        moved.points = moved.points.map((p) => ({ x: p.x + dx, y: p.y + dy }));
        if (moved.type === 'polyline') updatePolylineBox(moved);
        if (moved.type === 'point') Object.assign(moved, moved.points[0]);
    }
    succeed(selected, moved);
    setAnnotations(inView.annotations.map((a) => (a === selected ? moved : a)));
    select(moved);
}

const onObject = (run: () => void): Handler => ({ run, when: () => selection.annotation !== null });
const onBox3D = (run: () => void): Handler => ({ run, repeats: true, when: () => selection.annotation?.type === 'box3d' });

function handlers(commands: () => Command[]): Handlers {
    const brush = (delta: number): Handler => ({
        repeats: true,
        run: () => {
            resizeBrush(delta);
        },
    });
    const nudges = Object.fromEntries(DIRECTIONS.map((direction) => [
        `object.nudge_${direction}`, { ...onObject(() => nudge(direction)), repeats: true },
    ]));
    return {
        'palette.open': () => void openPalette(commands()),
        'help.open': toggleShortcutsHelp,
        'guide.open': () => void openGuide(),
        'image.save': button('save-btn'),
        'image.approve': button('approve-btn'),
        'suggestion.accept': { run: acceptSuggestion, when: () => chosenSuggestion() !== null },
        'suggestion.reject': { run: rejectSuggestion, when: () => chosenSuggestion() !== null },
        'suggestion.next': { run: nextSuggestion, repeats: true, when: canGoToSuggestion },
        'classes.search': () => requireId('class-search-input').focus(),
        'image.previous': { run: () => stepImage(-1), repeats: true, when: () => canStepImage(-1) },
        'image.next': { run: () => stepImage(1), repeats: true, when: () => canStepImage(1) },
        'image.browse': button('viewport-btn-annotation'),
        'keypoints.occluded': { run: toggleOccluded, when: isPlacingKeypoints },
        'keypoints.skip': { run: skipKeypoint, when: isPoseStarted },
        'edit.undo': { run: undoLast, repeats: true, when: canUndoLast },
        // A step forward would change the shapes under the one being drawn.
        'edit.redo': { run: redo, repeats: true, when: () => !inHand.draft && redoable() },
        'history.open': pane('history'),
        'edit.delete': onObject(deletePicked),
        'edit.duplicate': onObject(duplicateSelected),
        'edit.copy': onObject(() => void copySelected()),
        'edit.paste': () => void paste(),
        'edit.deselect': onObject(() => {
            select(null);
            selectPoint(-1);
        }),
        'attributes.mode': { run: toggleAttributeMode, when: hasObjects },
        ...nudges,
        'object.rotate': {
            run: () => {
                startRotating();
            },
            release: () => {
                stopRotating();
            },
            when: () => work.type.rotates && (selection.annotation?.type === 'rect' || selection.annotation?.type === 'obbox'),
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
        'view.reset': () => onTap(resetView),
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
    if (reorderSelected(step)) selectPoint(-1);
}

/** While a shape is being drawn: Enter finishes it, Backspace takes its last point back, Esc drops it. */
const drawingKeys: KeyLayer = (combo) => {
    if (!inHand.draft) return false;
    if (combo === 'enter' && inHand.draft.type === 'polyline') commitPolyline();
    else if (combo === 'enter') commitPolygon();
    else if (combo === 'backspace' || combo === 'delete') drawing.takeBack();
    else if (combo === 'esc') drawing.drop();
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
    const editing = (layer: KeyLayer): KeyLayer => (combo, event) => !inView.readOnly && layer(combo, event);
    const classKeys: KeyLayer = (combo) => {
        const name = classes.classFor(combo);
        if (name === undefined) return false;
        classes.pick(name);
        return true;
    };
    const commands = (): Command[] => [
        ...Object.entries(work.colours).map(([name, colour]) => ({
            label: name, group: 'Class', colour, key: classes.keyFor(name),
            blocked: inView.readOnly ? 'This annotation is read-only' : undefined,
            run: () => classes.pick(name),
        })),
        ...(tasks.length > 1 ? tasks.map((task, index) => ({
            label: `Switch to ${task.name}`, group: 'Task', key: index < 9 ? `alt+${index + 1}` : undefined,
            run: () => switchTask(task),
        })) : []),
    ];
    initActions({
        editor: 'image',
        types: () => [work.type.key],
        active: () => requireId('annotation-view').classList.contains('show'),
        readOnly: () => inView.readOnly,
        elsewhere: () => void chooseCommand(queryAll('#grid-view > :is(.vb-toolbar, .vb-filters)').flatMap((bar) => barCommands(bar, 'Images'))),
        // What is being drawn comes before everything: its Esc drops it, not the mode around it.
        layers: [editing(keypointsKeys), editing(drawingKeys), editing(attributeModeKeys), editing(classKeys),
                 editing(attributeKeys), imageFieldKeys, taskKeys],
        handlers: handlers(commands),
        absent: () => (tasks.length > 1 ? [] : ['tasks.digit']),
    });
    initShortcutsHelp();
}
