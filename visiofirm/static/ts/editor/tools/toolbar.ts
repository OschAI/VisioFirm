import { shownOtherView } from '../state/otherView.js';
import { media, tasks } from '../state/page.js';
import { NO_POINT, select, selectPoint } from '../state/selection.js';
import { work } from '../state/task.js';
import { inHand, setDraft, takeTool } from '../state/tool.js';
import { grid, showGrid, zoomBy } from '../state/view.js';
import { annotationTypeUI, type Tool } from '../../core/annotypes/registry.js';
import { resetView } from '../drawing.js';
import { stepImage } from '../../project/browser/opening.js';
import { duplicateSelected, redo } from '../annotations.js';
import { deletePicked, undoLast } from './points.js';
import { byId, requireQuery, setPicked } from '../../core/dom.js';
import { prepareSegmentor } from './sam.js';
import { resetKeypointsPlacement, updateKeypointsHint } from './keypoints.js';
import { showOverflow } from '../../ui/overflow.js';
import { setTip } from '../../ui/tooltip.js';
import { keyOfAction } from '../../ui/keyboard/actions.js';

/** The pickable modes, as the template's ``#<tool>-mode`` buttons name them. */
const MODES: readonly Tool[] = [
    'rect', 'polygon', 'magic', 'brush', 'eraser', 'fill', 'box3d', 'keypoints', 'polyline', 'point', 'select',
    'order',
];

/**
 * Show the active task's tools only. The page renders the tools of every task
 * the project has; a project of one task shows them all, as it always did.
 */
export function showTaskTools(): void {
    // Select picks shapes, whichever type drew them, and from an image's class those of the other
    // tasks; a label map has none, nor has a project of image classes alone.
    const pickable = !work.type.paints && tasks.some((task) => !annotationTypeUI(task.type).perItem);
    for (const tool of MODES) {
        const button = byId(`${tool}-mode`);
        if (button) button.hidden = tool === 'select' ? !pickable : !work.type.tools.includes(tool);
    }
    const ocr = work.type.key === 'text_region';
    const rect = byId('rect-mode');
    if (rect) {
        rect.dataset.action = ocr ? 'tool.text_box' : 'tool.rect';
        setTip(rect, ocr ? 'Text box' : 'Rectangle', keyOfAction(rect.dataset.action));
    }
    updateButtonStates();
}

/** The tools whose buttons are on the page: only those the project's tasks use. */
function onPress(tools: readonly Tool[], pressed: (tool: Tool) => void): void {
    for (const tool of tools) byId(`${tool}-mode`)?.addEventListener('click', () => pressed(tool));
}

/** What taking each tool in hand lets go of. */
function initTools(): void {
    onPress(['rect', 'polygon', 'brush', 'eraser', 'fill'], (tool) => {
        takeTool(tool);
        select(null);
        setDraft(null);
        updateButtonStates();
    });
    onPress(['keypoints', 'polyline', 'point'], (tool) => {
        if (tool === 'keypoints' || inHand.draft?.type === 'keypoints') resetKeypointsPlacement();
        takeTool(tool);
        select(null);
        selectPoint(NO_POINT);
        if (tool !== 'keypoints') setDraft(null);
        updateButtonStates();
        updateKeypointsHint();
    });
    onPress(['box3d'], (tool) => {
        takeTool(tool);
        select(null);
        updateButtonStates();
    });
    onPress(['select'], (tool) => {
        takeTool(tool);
        updateButtonStates();
    });
    onPress(['order'], (tool) => {
        takeTool(tool);
        setDraft(null);
        updateButtonStates();
    });
    onPress(['magic'], (tool) => {
        takeTool(tool);
        updateButtonStates();
        // Load the server's model and encode this image now, so the
        // first click does not wait for both. A scene's one click needs
        // no model: it is fitted to the points.
        if (media !== 'scene') void prepareSegmentor();
    });
    // A 3D scene starts on the one-click box, which fits itself to what is clicked.
    if (media === 'scene' && byId('box3d-mode')) takeTool('magic');
}

/** The zoom buttons' step, in whichever view is showing. */
function zoom(factor: number): void {
    const other = shownOtherView();
    if (other) {
        other.zoom(factor);
        return;
    }
    zoomBy(factor);
}

export function initToolControls(): void {
    for (const strip of ['.canvas-controls', '#class-tags-container']) showOverflow(requireQuery(strip));
    initTools();
    const buttons: Record<string, () => void> = {
        'reset-view': resetView,
        'undo-btn': undoLast,
        'redo-btn': redo,
        'delete-btn': deletePicked,
        'zoom-in-btn': () => zoom(1.1),
        'zoom-out-btn': () => zoom(0.9),
        'duplicate-btn': duplicateSelected,
        'prev-image-btn': () => stepImage(-1),
        'next-image-btn': () => stepImage(1),
    };
    // Not every page has them all: a label map has nothing to duplicate.
    for (const [id, press] of Object.entries(buttons)) byId(id)?.addEventListener('click', press);
    const gridButton = byId('grid-btn');
    gridButton?.addEventListener('click', () => setPicked(gridButton, toggleGrid(), 'active'));
    showTaskTools();
}

/** Show or hide the grid of whichever view is showing; true when it is now shown. */
export function toggleGrid(): boolean {
    const other = shownOtherView();
    if (other) return other.toggleGrid();
    showGrid(!grid.shown);
    return grid.shown;
}

function updateButtonStates() {
    document.querySelectorAll<HTMLElement>('.control-btn').forEach(btn => {
        if (btn.id.endsWith('-mode')) setPicked(btn, btn.id === `${inHand.tool}-mode`, 'active');
    });
}
