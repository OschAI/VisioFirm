/** The image editor's page: starts each part of the grid and the editor, and connects them. */
import { byId, query, requireId, requireQuery } from '../core/dom.js';
import { initTimeTracking } from '../core/timeTracking.js';
import { setViews } from '../core/tourHooks.js';
import { foundBulkView, initBulkActions } from '../project/browser/bulkActions.js';
import { initImageBrowser, showUnsaved } from '../project/browser/images.js';
import { type Beside, currentImageSummary } from '../project/browser/opening.js';
import { reloadImages } from '../project/browser/source.js';
import { refreshShortcutsHelp } from '../ui/keyboard/shortcutsHelp.js';
import { mountDisplayPopover } from '../ui/preferenceForm.js';
import { initSelects } from '../ui/select.js';
import { initSteppers } from '../ui/stepper.js';
import { reattachJobs } from '../ui/tray.js';
import { keepTrayOver } from '../ui/trayPlace.js';
import { initImageActions } from './actions.js';
import { approveMerge, initSaveHandling } from './approving.js';
import { initAutosave, keepDraft } from './autosave.js';
import { attributesOnTask, initImageAttributes } from './attributeMode.js';
import { followCanvasContainer } from './canvasSize.js';
import { chooseClass, classForKey, initClassBar, keyOfClass, renderClassTags } from './classBar.js';
import { initAcceptDialog } from './dialogs/acceptPredictions.js';
import { initExportDialog } from './dialogs/export.js';
import { initImportDialog } from './dialogs/importImages.js';
import { initPreannotationDialog } from './dialogs/preannotation.js';
import { preannotationView, type ProposalsPage } from './dialogs/preannotationJob.js';
import { initDrawing, onEdit } from './drawing.js';
import { initSuggestions } from './suggestions.js';
import { keepCurrentEdits, reloadCurrentImage, selectImage } from './imageLoading.js';
import { initAnnotationInteraction, letGo } from './interaction.js';
import { nameInAddress, openEditorForTour, startViews, switchToAnnotationView, switchToGridView } from './openAndClose.js';
import { initImageFieldPanel, saveImageFields } from './panels/fields.js';
import { initHistoryPanel } from './panels/history.js';
import { initObjectPanel } from './panels/object.js';
import { initOcrPanel, refreshOcrPanel, showOcrPane } from './panels/ocr.js';
import { initSidePanel, showPane } from './panels/side.js';
import { initPredictionFilter } from './predictionFilter.js';
import { initSelectedImages, showSelected } from './selectedImages.js';
import { settleConflict, watchAssistantChanges } from './serverChanges.js';
import { initGuide, offerGuide } from './shared/guide.js';
import { initEditorSaves, onSaveState, unsavedEdits, unsavedKeys } from './shared/saves.js';
import { inView } from './state/image.js';
import { config, filenameOf, media, projectName } from './state/page.js';
import { work } from './state/task.js';
import { initAnnotationTabs, answersInView } from './tabs.js';
import { initTaskSwitcher } from './taskSwitcher.js';
import { updateKeypointsHint } from './tools/keypoints.js';
import { initMaskEditor } from './tools/mask.js';
import { initToolControls, showTaskTools } from './tools/toolbar.js';
import { keepPictures, preparePictures } from './pictures.js';
import { prefetchScene } from './views/scenes.js';
import { initViewModes } from './views/viewModes.js';
import { approveLabel, initWorkflow } from './workflow.js';

const urlsOf = ({ next, previous }: Beside): string[] => [next, previous].flatMap((near) => near?.url ?? []);

/** The grid of images, and the buttons over it. */
function initGrid(): void {
    setViews({ editor: openEditorForTour, pictures: switchToGridView });
    if (byId('bulk-popover')) initBulkActions(config);
    startViews(initImageBrowser({
        open: (index) => void switchToAnnotationView(index),
        show: async (url, retry) => {
            const shown = await selectImage(url, { retry });
            if (shown) nameInAddress(url);
            return shown;
        },
        keep: (image, beside) => keepPictures(image.url, urlsOf(beside)),
        prepare: (image, beside) => {
            // Scenes are tens of megabytes: only the next one.
            if (media === 'scene') return beside.next && prefetchScene(beside.next.filename);
            return preparePictures(image.url, urlsOf(beside));
        },
    }, showSelected));
    requireId('viewport-btn-grid').addEventListener('click', () => void switchToAnnotationView());
    requireId('viewport-btn-annotation').addEventListener('click', switchToGridView);
    initSelectedImages();
    if (config.canImport) initImportDialog();
    if (config.canExport) initExportDialog();
    initAcceptDialog();
}

/** The panels beside the canvas. */
function initPanels(): void {
    initSidePanel();
    initImageFieldPanel({
        project: projectName,
        writable: config.canWrite !== false,
        shown: currentImageSummary,
        answers: answersInView,
        showPane,
        onEdit,
    });
    initObjectPanel();
    initImageAttributes();
    initHistoryPanel();
    initOcrPanel();
}

/** The canvas, its tools and keys, and what is saved of it. */
function initEditor(): void {
    initDrawing();
    followCanvasContainer();
    initToolControls();
    keepTrayOver(requireQuery('.image-container'), requireQuery('.canvas-controls'));
    if (work.type.paints) initMaskEditor();
    initAnnotationInteraction();
    initGuide({ project: projectName, writable: config.canAdminister === true });
    window.addEventListener('vf:image-details', () => void offerGuide());
    initImageActions({
        classFor: classForKey,
        keyFor: keyOfClass,
        pick: chooseClass,
    });
    initSaveHandling();
    initSuggestions();
    initAnnotationTabs({
        keep: keepCurrentEdits, reload: reloadCurrentImage, approveLabel, started: saveImageFields,
        approveMerge: (filename, kept, fields) => void approveMerge(filename, kept, fields),
    });
    initPanels();
    initWorkflow();
    initTaskSwitcher({
        leave: () => letGo('task'),
        refresh: () => {
            renderClassTags();
            showTaskTools();
            refreshShortcutsHelp();
            updateKeypointsHint();
            refreshOcrPanel();
            if (work.type.key === 'text_region') showOcrPane();
            attributesOnTask();
        },
    });
    initPredictionFilter();
    updateKeypointsHint();
}

/** Pre-annotation, and what its proposals and other jobs change here. */
function initProposals(): void {
    const proposals: ProposalsPage = {
        review: () => {
            switchToGridView();
            query('.vb-filters [data-status="pre_annotated"]')?.click();
        },
        refresh: () => {
            void reloadImages();
            // The image in view too, unless it holds edits of the annotator's.
            if (inView.url && !unsavedEdits(inView.editKey)) void reloadCurrentImage();
        },
    };
    initPreannotationDialog(proposals);
    // One started before this page was opened (or reloaded), or by the assistant, is a job on the server.
    const followJobs = (): Promise<void> => reattachJobs((job) => (job.kind === 'preannotate' && job.target === `preannotate:${projectName}`
        ? preannotationView(proposals, null, null, null) : foundBulkView(job, proposals.refresh))).catch((): void => undefined);
    void followJobs();
    watchAssistantChanges(followJobs);
}

document.addEventListener('DOMContentLoaded', () => {
    initSelects();
    initSteppers();
    // Someone who may only look does no work to count.
    if (config.canWrite !== false) initTimeTracking(projectName);
    initEditorSaves(requireId('save-chip-host'), filenameOf, { conflict: settleConflict, keep: keepDraft });
    // The answers to an image's fields are saved apart, and go by its id.
    onSaveState(() => showUnsaved(new Set(unsavedKeys().filter((key) => !key.startsWith('answers:')).map(filenameOf))));
    if (config.canWrite !== false) initAutosave();
    mountDisplayPopover();
    // The view switch only exists on a 3D project's page; on every other
    // setup type the markup is absent and this does nothing.
    initViewModes();
    initClassBar();
    initGrid();
    initEditor();
    initProposals();
});
