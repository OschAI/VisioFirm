/** The tools and buttons beside the canvas, and saving and accepting. */
import { byId, requireId, setPicked } from '../core/dom.js';
import { did } from '../core/tourHooks.js';
import { initEditorSaves } from '../editor/shared/saves.js';
import { notify, notifyError } from '../ui/tray.js';
import { keepFrames } from './autosave.js';
import { acceptProposals } from './changes.js';
import { deleteSelected, duplicateSelected, redo, undo } from './edits.js';
import { savedName, settleFrames } from './conflicts.js';
import { saveDraftFields, saveFields, validateFields } from './items/fields.js';
import { updateKeypointsHint } from './keypoints.js';
import { drawing, drop, release } from './letGo.js';
import { navigateVideo } from './loading.js';
import { refusedNote } from './refusals.js';
import { savedFirst } from './savedFirst.js';
import { reloadAnnotations, saveFrames, videoIdOf } from './saving.js';
import { clip } from './state/clip.js';
import { outlines, posed, writable } from './state/page.js';
import { inHand, takeTool, type Tool } from './state/tool.js';
import { grid, resetView, showGrid, zoomBy } from './state/view.js';

const TOOLS: readonly Tool[] = ['rect', 'polygon', 'keypoints', 'select'];

export function pickTool(tool: Tool): void {
    // A pose goes on when its own tool is picked again.
    if (tool !== 'keypoints' || inHand.draft?.type !== 'keypoints') drop();
    takeTool(tool);
    for (const other of TOOLS) {
        const button = byId(`${other}-mode`);
        if (button) setPicked(button, other === tool, 'active');
    }
    updateKeypointsHint();
}

export function toggleGrid(): void {
    showGrid(!grid.shown);
    setPicked(requireId('grid-btn'), grid.shown, 'active');
}

/** An edit of what is on the frame: a drag that is still held ends first, as an edit of its own. */
export const afterDrag = (edit: () => void) => (): void => {
    release();
    edit();
};

/** Save the video's frames, whatever is wrong with its fields, and its own fields, events and segments. */
export async function saveAll(): Promise<void> {
    const videoId = clip.id;
    const frames = saveFrames();
    const valid = await validateFields();
    // Left meanwhile: its answers were saved then.
    if (clip.id !== videoId) return;
    const answered = await (valid ? saveFields() : saveDraftFields());
    if (await frames && valid && answered) did('saved');
}

async function acceptTracked(): Promise<void> {
    const videoId = clip.id;
    if (videoId === null || !(await savedFirst('Nothing accepted'))) return;
    try {
        const accepted = await acceptProposals(videoId);
        await reloadAnnotations();
        const noun = posed ? `pose${accepted === 1 ? '' : 's'}` : `box${accepted === 1 ? '' : 'es'}`;
        notify({ tone: 'ok', title: `Accepted ${accepted.toLocaleString()} tracked ${noun}` });
    } catch (error) {
        notifyError('Could not accept the tracked boxes', error);
        // They may have been: what the server has is shown.
        await reloadAnnotations().catch(() => null);
    }
}

/** Undo takes back the last point of what is being drawn, or what Esc dropped, before any edit. */
export function undoLast(): void {
    if (drawing.takeBack()) return;
    if (drawing.isDropped()) drawing.bringBack();
    else afterDrag(undo)();
}

export function initToolbar(): void {
    const buttons: Record<string, () => void> = {
        'undo-btn': undoLast,
        'redo-btn': afterDrag(redo),
        'delete-btn': afterDrag(() => void deleteSelected()),
        'duplicate-btn': afterDrag(duplicateSelected),
        'grid-btn': toggleGrid,
        'reset-view': resetView,
        'zoom-in-btn': () => zoomBy(1.2),
        'zoom-out-btn': () => zoomBy(1 / 1.2),
        'prev-video-btn': () => navigateVideo(-1),
        'next-video-btn': () => navigateVideo(1),
        'save-btn': () => void saveAll(),
    };
    for (const [id, run] of Object.entries(buttons)) requireId(id).addEventListener('click', run);
    byId('accept-btn')?.addEventListener('click', () => void acceptTracked());
    for (const tool of TOOLS) byId(`${tool}-mode`)?.addEventListener('click', () => pickTool(tool));
    pickTool(!writable ? 'select' : posed ? 'keypoints' : outlines ? 'polygon' : 'rect');
    initEditorSaves(requireId('save-chip-host'), (key) => savedName(videoIdOf(key)), {
        conflict: (key, save) => settleFrames(videoIdOf(key), save),
        refused: (key) => refusedNote(videoIdOf(key)),
        keep: keepFrames,
    });
}
