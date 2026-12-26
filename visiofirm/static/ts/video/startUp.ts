/** The video editor's page: starts each part and connects them. */
import { queryAll, requireQuery } from '../core/dom.js';
import { onPreferencesChange } from '../core/preferences.js';
import { initGuide, offerGuide } from '../editor/shared/guide.js';
import { initShortcutsHelp } from '../ui/keyboard/shortcutsHelp.js';
import { showOverflow } from '../ui/overflow.js';
import { mountDisplayPopover } from '../ui/preferenceForm.js';
import { initSelects } from '../ui/select.js';
import { initSteppers } from '../ui/stepper.js';
import { keepTrayOver } from '../ui/trayPlace.js';
import { initVideoActions } from './actions.js';
import { watchAssistantChanges } from './assistantChanges.js';
import { attributesOnResize, initAttributeMode } from './attributeMode.js';
import { initAutosave } from './autosave.js';
import { initClassBar } from './classBar.js';
import { drawCanvas } from './draw/canvas.js';
import { initExportDialog } from './exportDialog.js';
import { initInteraction } from './interaction.js';
import { initFields } from './items/fields.js';
import { updateKeypointsHint } from './keypoints.js';
import { initVideos } from './loading.js';
import { initPanel } from './panel.js';
import { onFrame } from './player.js';
import { initRangeBar } from './rangeBar.js';
import { showSaveState } from './saving.js';
import { onEdited, onRead } from './state/frames.js';
import { config, projectName, writable } from './state/page.js';
import { drawWith, requestDraw } from './state/redraw.js';
import { onSelection } from './state/selection.js';
import { resetView, sizeView, stage } from './state/view.js';
import { drawTimeline } from './timeline/draw.js';
import { initNames } from './timeline/names.js';
import { initTimeline } from './timeline/pointer.js';
import { canvas as timelineCanvas, followPlayhead, sizeTimeline } from './timeline/scale.js';
import { initToolbar } from './toolbar.js';
import { followEarlierRuns } from './tracking.js';
import { initTrackDialog } from './trackDialog.js';
import { initTransport } from './transport.js';

/** The canvas and the timeline take the room they have, and the whole picture is shown. */
function fit(): void {
    // On a short canvas they take two columns.
    sizeView(stage.clientWidth, stage.clientHeight, stage.clientWidth - requireQuery('.canvas-controls', stage).offsetLeft);
    resetView();
    attributesOnResize();
    sizeTimeline(timelineCanvas.clientWidth);
}

initSelects();
initSteppers();
mountDisplayPopover();
queryAll('.canvas-controls, .classes-bottom').forEach(showOverflow);
initClassBar();
initTransport();
initRangeBar();
initToolbar();
initInteraction();
initTimeline();
initNames();
initTrackDialog();
if (config.canExport) initExportDialog();
initPanel();
initFields();
initAttributeMode();
initGuide({ project: projectName, writable: config.canAdminister === true });
initVideoActions();
initShortcutsHelp();
void offerGuide();

onFrame(followPlayhead);
onFrame(updateKeypointsHint);
onRead(updateKeypointsHint);
onSelection(updateKeypointsHint);
onEdited(() => showSaveState());
if (writable) initAutosave();
drawWith({ canvas: drawCanvas, timeline: drawTimeline });
onPreferencesChange(requestDraw);
new ResizeObserver(fit).observe(stage);
keepTrayOver(stage, requireQuery('.canvas-controls', stage));
void followEarlierRuns();
watchAssistantChanges();
initVideos();
