/** What each action of the video editor does, and the keys that depend on what is in hand. */
import { requireId } from '../core/dom.js';
import { openGuide } from '../editor/shared/guide.js';
import { fieldKeys } from '../editor/shared/itemFields.js';
import { hotkeyOf, nextValue } from '../ui/fields/index.js';
import { initActions, isPressable, type Handler, type Handlers, type KeyLayer } from '../ui/keyboard/actions.js';
import { openPalette } from '../ui/keyboard/palette.js';
import { toggleShortcutsHelp } from '../ui/keyboard/shortcutsHelp.js';
import { attributeModeKeys, hasObjects, toggleAttributeMode } from './attributeMode.js';
import { classCommands, classKeys } from './classBar.js';
import { commitPolygon } from './drawShape.js';
import {
    canPaste, copySelected, deleteSelected, duplicateSelected, makeKeyframe, paste, redo,
} from './edits.js';
import { canJump, deleteSelectedItem, finishSegment, jump, markEvent, startSegment } from './items/marking.js';
import { itemStore, pickedItem, pickItem, timelineTasks } from './items/store.js';
import { isPlacingKeypoints, keypointsKeys, skipKeypoint, toggleOccluded } from './keypoints.js';
import { drawing } from './letGo.js';
import { isVideoReady, navigateVideo, videoItems } from './loading.js';
import { attributesOf, setAttribute } from './panel.js';
import { goTo, stepKeyframe, toggleLoop, togglePlaying } from './transport.js';
import { lastIndex } from './state/clip.js';
import { inView } from './state/frames.js';
import { tasks, writable } from './state/page.js';
import { markRange, range, setRange } from './state/range.js';
import { select, selection } from './state/selection.js';
import { inHand } from './state/tool.js';
import { resetView, zoomBy } from './state/view.js';
import { canZoomIn, canZoomOut, zoomTimeline } from './timeline/scale.js';
import { afterDrag, saveAll, toggleGrid, undoLast } from './toolbar.js';
import { openTracker } from './trackDialog.js';
import { canEdit } from './waiting.js';

const isSelected = (): boolean => selection.annotation !== null;
const onObject = (run: () => void): Handler => ({ run, when: isSelected });
const goingTo = (index: () => number, when: () => boolean): Handler => ({ repeats: true, run: () => goTo(index()), when });
const hasEarlier = (): boolean => inView.index > 0;
const hasLater = (): boolean => inView.index < lastIndex();
const anotherVideo = (step: -1 | 1): Handler => ({ run: () => navigateVideo(step), when: () => videoItems.length > 1 });
const anotherItem = (step: -1 | 1): Handler => ({ run: () => jump(step), when: canJump });
const keyframe = (step: -1 | 1): Handler => ({ repeats: true, run: () => stepKeyframe(step) });
const tool = (id: string): Handler => ({ run: () => requireId(id).click(), when: () => isPressable(id) });

const handlers: Handlers = {
    'palette.open': () => void openPalette(classCommands()),
    'help.open': toggleShortcutsHelp,
    'guide.open': () => void openGuide(),
    'video.save': () => void saveAll(),
    'classes.search': () => requireId('class-search-input').focus(),
    'video.play': togglePlaying,
    'video.frame_previous': goingTo(() => inView.index - 1, hasEarlier),
    'video.frame_next': goingTo(() => inView.index + 1, hasLater),
    'video.keyframe_previous': keyframe(-1),
    'video.keyframe_next': keyframe(1),
    'video.first': goingTo(() => 0, hasEarlier),
    'video.last': goingTo(lastIndex, hasLater),
    'video.loop': toggleLoop,
    'video.previous': anotherVideo(-1),
    'video.next': anotherVideo(1),
    'keypoints.occluded': { run: toggleOccluded, when: isPlacingKeypoints },
    'keypoints.skip': { run: skipKeypoint, when: isPlacingKeypoints },
    'timeline.segment': { run: startSegment, release: finishSegment },
    'timeline.event': markEvent,
    'timeline.previous': anotherItem(-1),
    'timeline.next': anotherItem(1),
    'range.start': () => markRange('start'),
    'range.end': () => markRange('end'),
    'range.clear': { run: () => setRange(null), when: () => range.selected !== null },
    'video.track': () => void openTracker(),
    'video.keyframe': { run: afterDrag(makeKeyframe), when: () => selection.annotation?.isPreannotation === true },
    'timeline.zoom_in': { run: () => zoomTimeline(1.5), repeats: true, when: canZoomIn },
    'timeline.zoom_out': { run: () => zoomTimeline(1 / 1.5), repeats: true, when: canZoomOut },
    'edit.undo': { run: undoLast, repeats: true },
    'edit.redo': { run: afterDrag(redo), repeats: true },
    'edit.delete': {
        run: () => { if (isSelected()) afterDrag(() => void deleteSelected())(); else void deleteSelectedItem(); },
        when: () => isSelected() || pickedItem() !== null,
    },
    'edit.duplicate': onObject(afterDrag(duplicateSelected)),
    'edit.copy': onObject(copySelected),
    'edit.paste': { run: afterDrag(() => { if (canEdit()) paste(); }), when: () => canPaste() && isVideoReady() },
    'edit.deselect': onObject(() => select(null)),
    'attributes.mode': { run: toggleAttributeMode, when: hasObjects },
    'tool.select': tool('select-mode'),
    'tool.rect': tool('rect-mode'),
    'tool.polygon': tool('polygon-mode'),
    'tool.video_keypoints': tool('keypoints-mode'),
    'video.fit': resetView,
    'view.grid': toggleGrid,
    'video.zoom_in': { run: () => zoomBy(1.2), repeats: true },
    'video.zoom_out': { run: () => zoomBy(1 / 1.2), repeats: true },
};

/** While a shape is being drawn: Enter ends it, Backspace takes its last point back, Esc drops it. */
const drawingKeys: KeyLayer = (combo) => {
    if (!inHand.draft) return false;
    if (combo === 'enter') commitPolygon();
    else if (combo === 'backspace' || combo === 'delete') drawing.takeBack();
    else if (combo === 'esc') drawing.drop();
    else return false;
    return true;
};

/** Esc lets go of what is selected, then of the range. */
const escKeys: KeyLayer = (combo) => {
    if (combo !== 'esc') return false;
    if (isSelected()) select(null);
    else if (pickedItem()) pickItem(null);
    else if (range.selected) setRange(null);
    else return false;
    return true;
};

/** A hotkey of the selected object's attributes: Alt with a digit. */
const attributeKeys: KeyLayer = (combo) => {
    const selected = writable ? selection.annotation : null;
    const found = selected && attributesOf(selected).find(({ defn }) => hotkeyOf(defn) === combo);
    const next = found && nextValue(found.defn, found.value);
    if (!selected || !found || next === undefined) return false;
    void setAttribute(selected, found.defn.key, next);
    return true;
};

export function initVideoActions(): void {
    initActions({
        editor: 'video',
        // Every task of a video is in hand at once, its events and segments too.
        types: () => [...tasks, ...timelineTasks()].map((task) => task.type),
        active: () => true,
        readOnly: () => !writable,
        // What is being drawn comes first: its Esc drops it, not the mode around it.
        layers: [keypointsKeys, drawingKeys, attributeModeKeys, escKeys, classKeys, attributeKeys,
                 (combo) => fieldKeys(itemStore, combo)],
        handlers,
    });
}
