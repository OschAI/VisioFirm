/**
 * What the browser suites and the tutorials reach of the image editor, as
 * /dev/js/editor.js of their servers: one name for each thing they look at or
 * do, so that they do not know in which module the editor keeps it.
 */
import { duplicateSelected, pushToUndoStack, undo, undoable } from '../../visiofirm/static/ts/editor/annotations.js';
import { markBox3DEdited, saveBox3DEdits } from '../../visiofirm/static/ts/editor/box3dSaves.js';
import { setAttribute } from '../../visiofirm/static/ts/editor/panels/object.js';
import { orderAnnotation, reorderLine } from '../../visiofirm/static/ts/editor/panels/ocr.js';
import { annotationsChanged, inView } from '../../visiofirm/static/ts/editor/state/image.js';
import { pickClass, select, selection } from '../../visiofirm/static/ts/editor/state/selection.js';
import { work } from '../../visiofirm/static/ts/editor/state/task.js';
import { inHand, takeTool } from '../../visiofirm/static/ts/editor/state/tool.js';
import { canvas, grid, toCanvasCoords, viewport } from '../../visiofirm/static/ts/editor/state/view.js';
import { isAnnotationPickable, isAnnotationVisible } from '../../visiofirm/static/ts/editor/state/visible.js';
import { saveDraft } from '../../visiofirm/static/ts/editor/tabs.js';
import { placeBox3D } from '../../visiofirm/static/ts/editor/tools/box3d.js';
import { segmentArea } from '../../visiofirm/static/ts/editor/tools/sam.js';
import { nudgeBox3D } from '../../visiofirm/static/ts/editor/views/boxPanel.js';
import { handles } from '../../visiofirm/static/ts/scene3d/camera.js';
import { lastOpen } from '../../visiofirm/static/ts/project/browser/opening.js';

export const editor = {
    canvas, viewport,
    /** The URL of the image in view; null before the first. */
    get url() { return inView.url; },
    get editKey() { return inView.editKey; },
    /** Its place in the grid. */
    get index() { return lastOpen(); },
    get annotations() { return inView.annotations; },
    get selected() { return selection.annotation; },
    /** The point or handle picked on it; -1 for none. */
    get point() { return selection.point; },
    get className() { return selection.className; },
    /** The class of a classified image. */
    get imageClass() { return selection.imageClass; },
    get tool() { return inHand.tool; },
    /** The shape being drawn. */
    get draft() { return inHand.draft; },
    get task() { return work.task.key; },
    get undoable() { return undoable(); },
    /** Where the handles of the selected 3D box are, in image pixels. */
    get boxHandles() { return selection.annotation?.box3d ? handles(selection.annotation.box3d).map(({ at }) => at) : []; },
    get gridShown() { return grid.shown; },

    select, pickClass, takeTool, toCanvasCoords,
    /** To call after changing an annotation in place, as the editor does. */
    annotationsChanged,
    isVisible: isAnnotationVisible,
    isPickable: isAnnotationPickable,

    // What the ways to edit end in.
    pushToUndoStack, undo, duplicateSelected, setAttribute, orderAnnotation, reorderLine, saveDraft,
    nudgeBox3D, markBox3DEdited, saveBox3DEdits, placeBox3D, segmentArea,
};
