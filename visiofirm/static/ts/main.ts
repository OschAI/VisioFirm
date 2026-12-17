import { plural, queryAll, readConfig, requireId } from './dom.js';
import { bindLabelSearch, filterLabels } from './labelSearch.js';
import {
    activeTask,
    activeType,
    annotations,
    claim,
    classColors,
    currentImage,
    currentEditKey,
    currentImageKey,
    filenameOf,
    initGlobals,
    projectName,
    isAnnotationLabelHidden,
    selectedAnnotation,
    selectedClass,
    selectedLabel,
    setAnnotations,
    setCurrentImage,
    setSelectedAnnotation,
    setSelectedClass,
    setSelectedLabel,
    media,
    onSelectionChange,
    ownTask,
    tasks,
    toggleHiddenAnnotationLabel,
} from './globals.js';
import { switchToAnnotationView, switchToGridView } from './viewManagement.js';
import { clearSelection, imageCounts, initImageBrowser, reloadImages, selectedImageUrls } from './imageBrowser.js';
import { initToolControls, showTaskTools } from './toolControls.js';
import { showPicked } from './ui/overflow.js';
import { initTaskSwitcher } from './editorTasks.js';
import { initMaskEditor } from './maskEditor.js';
import { initAnnotationInteraction } from './annotationInteraction.js';
import { initImageActions } from './imageActions.js';
import { initImageAttributes } from './imageAttributes.js';
import { initHistoryPanel } from './historyPanel.js';
import { initGuide, offerGuide } from './guide.js';
import { ClassKeys } from './classKeys.js';
import { refreshShortcutsHelp } from './shortcutsHelp.js';
import { initSaveHandling } from './saveHandling.js';
import {
    keepCurrentEdits, mergeServerCopy, observeCanvasContainer, reloadCurrentImage, resizeCanvas,
} from './imageHandling.js';
import { adoptEtag, initAnnotationTabs } from './annotationTabs.js';
import { initSidePanel } from './sidePanel.js';
import { initImageFieldPanel } from './fieldPanel.js';
import { initObjectPanel } from './objectPanel.js';
import { resetKeypointsPlacement, updateKeypointsHint } from './keypointsTool.js';
import { initOcrPanel, refreshOcrPanel, showOcrPane } from './ocrPanel.js';
import { initWorkflow } from './workflow.js';
import { initPredictionFilter, revealPredictions, updateAnnotationSummary } from './predictionFilter.js';
import { api } from './api.js';
import { initPreannotationDialog, preannotationView, type ProposalsPage } from './preannotationDialog.js';
import { drawImage } from './annotationDrawing.js';
import { initViewModes, refreshBoxFilters, resetViewMode } from './viewModes.js';
import { pushToUndoStack } from './annotationCore.js';
import { createImporter } from './importHandler.js';
import { downloadInTray } from './downloads.js';
import { initEditorSaves, unsavedEdits } from './editorSaves.js';
import type { AppConfig } from './types.js';
import { vfConfirm } from './ui/dialog.js';
import { initSelects } from './ui/select.js';
import { initSteppers, setStepper } from './ui/stepper.js';
import { keyCaps } from './ui/keyCaps.js';
import { setTip } from './ui/tooltip.js';
import { notify, notifyError, reattachJobs, type Note, type NoteAction } from './ui/tray.js';
import { mountDisplayPopover } from './preferences.js';
import { inkOn, normalizeHex } from './color.js';
import { bindSlider, setSlider } from './slider.js';
import { initTimeTracking } from './timeTracking.js';
import { initBulkActions } from './bulkActions.js';

/** What picks each class of the active task. */
let classKeys = new ClassKeys([]);

function generateClassTags() {
    classKeys = new ClassKeys(Object.keys(classColors), activeTask?.class_schemas);
    const container = document.getElementById('class-tags-container');
    container.innerHTML = '';

    // One compact button per label of the active task, filled with the label's
    // colour so it can be matched to the boxes at a glance, and its key beside it.
    const classification = activeType.perItem;
    const title = document.getElementById('class-bar-task');
    if (title) title.textContent = tasks.length > 1 ? `${activeTask?.name ?? ''} classes` : '';
    Object.entries(classColors).forEach(([cls, color]) => {
        const combo = classKeys.keyFor(cls);
        const hidden = isAnnotationLabelHidden(cls);
        const tag = document.createElement('div');
        tag.className = 'class-tag';
        tag.classList.toggle('hidden-class-tag', hidden);
        tag.dataset.class = cls;
        tag.style.setProperty('--class-colour', normalizeHex(color));
        tag.style.setProperty('--class-ink', inkOn(color));

        const pick = document.createElement('button');
        pick.type = 'button';
        pick.className = 'class-tag-label';
        pick.textContent = cls;
        setTip(pick, cls, combo);
        pick.addEventListener('click', () => chooseClass(cls));

        const visibilityBtn = document.createElement('button');
        visibilityBtn.type = 'button';
        visibilityBtn.className = 'class-visibility-btn';
        visibilityBtn.setAttribute('aria-label', hidden ? `Show ${cls}` : `Hide ${cls}`);
        setTip(visibilityBtn, visibilityBtn.getAttribute('aria-label'));
        visibilityBtn.innerHTML = `<i class="fas ${hidden ? 'fa-eye-slash' : 'fa-eye'}" aria-hidden="true"></i>`;
        visibilityBtn.addEventListener('click', () => {
            const isHidden = toggleHiddenAnnotationLabel(cls);
            if (isHidden && selectedAnnotation?.label === cls) {
                setSelectedAnnotation(null);
            }
            generateClassTags();
            filterClassTags();
            updateAnnotationSummary();
            drawImage();
            refreshBoxFilters();
        });

        tag.append(pick);
        if (combo) tag.append(keyCaps(combo, { hidden: true }));
        // A classification has no shapes to hide.
        if (!classification) tag.append(visibilityBtn);
        container.appendChild(tag);
    });
    updateClassTags();
}

/**
 * Pick a label: relabel the selected annotation, or set the class the next
 * one is drawn with.
 */
function chooseClass(cls: string): void {
    if (activeType.perItem) {
        // One label per image: picking it again takes it off. Other tasks keep theirs.
        revealPredictions();
        if (!pushToUndoStack()) return;
        const label = selectedLabel === cls ? null : cls;
        setSelectedLabel(label);
        const others = annotations.filter(a => !ownTask(a));
        setAnnotations(label
            ? [...others, claim({ type: activeType.shape, label, rotation: 0, isPreannotation: false })]
            : others);
        updateClassTags();
        drawImage();
        return;
    }
    if (selectedAnnotation) {
        if (selectedAnnotation.label === cls || !pushToUndoStack()) return;
        selectedAnnotation.label = cls;
        drawImage();
        updateClassTags();
        refreshOcrPanel();
        return;
    }
    setSelectedClass(cls);
    updateClassTags();
}

const classTags = () => queryAll('#class-tags-container .class-tag');

/** Show only the labels matching the search box. */
function filterClassTags(): void {
    filterLabels(requireId<HTMLInputElement>('class-search-input'), classTags());
}

/**
 * The assistant panel changed annotations on the server. The open image keeps
 * its local copy (it may hold unsaved edits), so offer a reload rather than
 * overwrite it.
 */
function watchAssistantChanges(): void {
    let notice: Note | null = null;
    let pending: number | undefined;
    window.addEventListener('vf:annotations-changed', () => {
        // The browser shows each image's status: re-read it, once per burst
        // of changes (a run touches many images in a row).
        window.clearTimeout(pending);
        pending = window.setTimeout((): void => { void reloadImages(); }, 500);
        if (!currentImageKey || notice?.element.isConnected) return;
        notice = notify({
            tone: 'info',
            title: 'The assistant changed annotations',
            body: unsavedEdits(currentEditKey) ? 'Your copy of this image has unsaved edits.' : 'This image may be among them.',
            actions: [
                { label: 'Reload', primary: true, run: (): void => { void reloadCurrentImage(); } },
                { label: 'Keep mine', run: (): void => undefined },
            ],
        });
    });
}

/**
 * A save refused because someone saved the image since it was read: take
 * their objects in beside the edits here (not for a label map, whose pixels
 * do not merge object by object), or write over theirs.
 */
function settleConflict(key: string, retry: () => void): NoteAction[] {
    const merge: NoteAction = {
        label: 'Compare & merge',
        primary: true,
        run: () => void mergeServerCopy(key).then(
            (added) => notify({
                tone: 'info',
                title: added ? `Added ${plural(added, 'object')} from their save` : 'Their save has nothing yours lacks',
                body: 'Check the image, then save it again.',
            }),
            (error: unknown) => notifyError('Could not read their save', error),
        ),
    };
    const overwrite: NoteAction = { label: 'Overwrite', run: () => { adoptEtag(filenameOf(key), null); retry(); } };
    return activeType.paints ? [overwrite] : [merge, overwrite];
}

document.addEventListener('DOMContentLoaded', function() {
    initGlobals();
    initSelects();
    initSteppers();
    initTimeTracking(projectName);
    initEditorSaves(requireId('save-chip-host'), filenameOf, settleConflict);
    watchAssistantChanges();
    mountDisplayPopover();
    // The view switch only exists on a 3D project's page; on every other
    // setup type the markup is absent and this does nothing.
    initViewModes({
        project: projectName,
        setImage: setCurrentImage,
        redraw: drawImage,
    });
    generateClassTags();
    onSelectionChange(updateClassTags);
    bindLabelSearch(requireId<HTMLInputElement>('class-search-input'), classTags, tag => chooseClass(tag.dataset.class));
    switchToGridView();

    const downloadBtn = requireId<HTMLButtonElement>('download-btn');
    const deleteBtn = requireId<HTMLButtonElement>('delete-images-btn');
    if (document.getElementById('bulk-popover')) initBulkActions(projectName);
    initImageBrowser(projectName, switchToAnnotationView, (count) => {
        downloadBtn.disabled = deleteBtn.disabled = count === 0;
        const assignBtn = document.getElementById('assign-btn');
        if (assignBtn instanceof HTMLButtonElement) assignBtn.disabled = count === 0;
        const selectAll = requireId<HTMLInputElement>('select-all-btn');
        selectAll.checked = count > 0;
        requireId('selection-count').textContent = count ? `${count.toLocaleString()} selected` : 'Select all';
    });
    requireId('viewport-btn-grid').addEventListener('click', () => switchToAnnotationView());
    requireId('viewport-btn-annotation').addEventListener('click', switchToGridView);
    requireId('image-strip').addEventListener('click', () => resetViewMode(drawImage));

    deleteBtn.addEventListener('click', async () => {
        const imageUrls = selectedImageUrls();
        const names = imageUrls.map(filenameOf);
        const confirmed = await vfConfirm({
            title: `Delete ${plural(names.length, 'image')}?`,
            body: 'Their annotations and predictions go too. A version tag keeps a copy if you made one.',
            items: names,
            confirm: `Delete ${plural(names.length, 'image')}`,
            danger: true,
        });
        if (!confirmed) return;
        try {
            await api.images.remove(projectName, imageUrls);
            clearSelection();
            await reloadImages();
            notify({ tone: 'ok', title: `Deleted ${plural(names.length, 'image')}` });
        } catch (error) {
            notifyError('Could not delete the images', error);
        }
    });

    initToolControls();
    if (activeType.paints) initMaskEditor();
    initAnnotationInteraction();
    initGuide({ project: projectName, writable: readConfig<AppConfig>().canWrite === true });
    window.addEventListener('vf:image-details', () => void offerGuide());
    initImageActions({
        classFor: (combo) => classKeys.classFor(combo),
        keyFor: (name) => classKeys.keyFor(name),
        pick: chooseClass,
    });
    initSaveHandling();
    initAnnotationTabs(keepCurrentEdits, reloadCurrentImage);
    initSidePanel();
    initImageFieldPanel({ project: projectName, writable: readConfig<AppConfig>().canWrite !== false });
    initObjectPanel();
    initImageAttributes();
    initHistoryPanel();
    initOcrPanel();
    initWorkflow();
    initTaskSwitcher({
        refresh: () => {
            generateClassTags();
            filterClassTags();
            showTaskTools();
            refreshShortcutsHelp();
            resetKeypointsPlacement();
            updateKeypointsHint();
            refreshOcrPanel();
            if (activeType.key === 'text_region') showOcrPane();
        },
        redraw: () => {
            updateClassTags();
            drawImage();
        },
    });

    const exportBtn = document.getElementById('export-btn');
    const exportModal = document.getElementById('export-modal');
    const exportCloseBtn = document.querySelector<HTMLElement>('.export-close-btn');
    const cancelExportBtn = document.getElementById('cancel-export');
    const confirmExportBtn = document.getElementById('confirm-export');
    const formatCards = document.querySelectorAll<HTMLElement>('.format-card');
    const nextExportBtn = document.getElementById('next-export-button');
    const backExportBtn = document.getElementById('back-export-button');
    const enableSplitting = document.getElementById('enable-splitting');
    const splitCheckboxes = document.querySelectorAll<HTMLElement>('input[name="split"]');
    const ratioControls = document.querySelectorAll<HTMLElement>('.ratio-control');
    const ratioTotal = document.getElementById('ratio-total-value');
    const ratioError = document.getElementById('ratio-error');
    const tabLinks = document.querySelectorAll<HTMLElement>('.tab-link');
    const tabContents = document.querySelectorAll<HTMLElement>('.tab-content');

    initPredictionFilter();

    tabLinks.forEach(link => {
        link.addEventListener('click', () => {
            const tabId = link.getAttribute('data-tab');
            tabLinks.forEach(l => {
                l.classList.toggle('active', l === link);
                l.setAttribute('aria-selected', String(l === link));
            });
            tabContents.forEach(content => content.classList.remove('active'));
            document.getElementById(tabId).classList.add('active');
            showExportStep(tabId === 'split-tab');
        });
    });

    enableSplitting.addEventListener('change', function() {
        const isEnabled = (this as HTMLInputElement).checked;
        document.querySelectorAll<HTMLElement>('.split-choice input:not(#train-split)').forEach(checkbox => {
            (checkbox as HTMLInputElement).disabled = !isEnabled;
        });
        updateRatioControls();
    });

    splitCheckboxes.forEach(checkbox => {
        checkbox.addEventListener('change', function() {
            updateRatioControls();
            adjustRatios();
        });
    });

    // The number beside each ratio slider is its value, and can be typed in.
    queryAll<HTMLInputElement>('.ratio-control .vf-slider').forEach(input => bindSlider(input));

    // Scoped to the ratio controls: bound to every numeric input on the page
    // this threw on the confidence slider and on any other panel's inputs,
    // because they have no .ratio-control to read a split name from.
    document.querySelectorAll<HTMLInputElement>(
        '.ratio-control input[type="range"], .ratio-control input[data-stepper]',
    ).forEach(input => {
        input.addEventListener('input', () => {
            const control = input.closest<HTMLElement>('.ratio-control');
            const split = control?.dataset.split;
            if (!split) return;
            const value = parseInt(input.value);

            if (input.type === 'range') {
                setStepper(requireId<HTMLInputElement>(`${split}-ratio-value`), value);
            } else {
                setSlider(requireId<HTMLInputElement>(`${split}-ratio`), value);
            }

            ratios[split] = value;
            adjustRatios();
        });
    });

    function updateRatioControls() {
        const isEnabled = (enableSplitting as HTMLInputElement).checked;
        const selectedSplits = Array.from(splitCheckboxes)
            .filter(cb => (cb as HTMLInputElement).checked)
            .map(cb => (cb as HTMLInputElement).value);

        ratioControls.forEach(control => {
            control.hidden = !isEnabled || !(control.dataset.split === 'train' || selectedSplits.includes(control.dataset.split));
        });
    }

    function adjustRatios() {
        if (!(enableSplitting as HTMLInputElement).checked) {
            ratios = { train: 100, test: 0, val: 0 };
            updateRatioInputs();
            ratioTotal.textContent = '100';
            ratioError.hidden = true;
            (document.getElementById('confirm-export') as HTMLInputElement).disabled = false;
            return;
        }

        const selectedSplits = Array.from(splitCheckboxes)
            .filter(cb => (cb as HTMLInputElement).checked)
            .map(cb => (cb as HTMLInputElement).value);

        if (selectedSplits.length === 1 && selectedSplits[0] === 'train') {
            ratios.train = 100;
            ratios.test = 0;
            ratios.val = 0;
            updateRatioInputs();
            ratioTotal.textContent = '100';
            ratioError.hidden = true;
            (document.getElementById('confirm-export') as HTMLInputElement).disabled = false;
            return;
        }

        const total = selectedSplits.reduce((sum, split) => sum + ratios[split], 0);

        ratioTotal.textContent = String(total);

        if (total !== 100) {
            ratioError.hidden = false;
            (document.getElementById('confirm-export') as HTMLInputElement).disabled = true;
        } else {
            ratioError.hidden = true;
            (document.getElementById('confirm-export') as HTMLInputElement).disabled = false;
        }
    }

    function updateRatioInputs() {
        for (const split in ratios) {
            setSlider(requireId<HTMLInputElement>(`${split}-ratio`), ratios[split]);
            setStepper(requireId<HTMLInputElement>(`${split}-ratio-value`), ratios[split]);
        }
    }

    let ratios: Record<string, number> = { train: 70, test: 15, val: 15 };

    const importModalElement = requireId('import-images-modal');
    const importForm = requireId<HTMLFormElement>('import-images-form');
    const importSubmitBtn = importForm.querySelector<HTMLButtonElement>('button[type="submit"]');
    const importer = createImporter(requireId('import-images-zone'), (ready) => {
        importSubmitBtn.disabled = !ready;
    });
    const scenes = media === 'scene';
    if (scenes) importer.setMedia('scenes');
    const noun = scenes ? 'scene' : 'image';
    // Set once the server has imported and there is a summary left to read.
    let imported = false;
    const openImport = () => {
        importer.reset();
        imported = false;
        importSubmitBtn.textContent = 'Import';
        importModalElement.style.display = 'flex';
    };
    requireId('import-images-btn').addEventListener('click', openImport);
    // Files dragged onto the page open the dialog, ready for the drop.
    document.addEventListener('dragover', (event) => {
        if (event.dataTransfer?.types.includes('Files') && importModalElement.style.display !== 'flex') {
            openImport();
        }
    });
    importModalElement.querySelector<HTMLElement>('.import-close-btn').addEventListener('click', () => {
        importModalElement.style.display = 'none';
        importer.reset();
    });

    importForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (imported) {
            importModalElement.style.display = 'none';
            return;
        }
        const uploadId = importer.uploadId;
        if (!uploadId) return;
        importSubmitBtn.disabled = true;
        importSubmitBtn.textContent = 'Importing\u2026';
        try {
            const result = await api.projects.importUpload(projectName, { upload_id: uploadId });
            await reloadImages();
            if (!result.rejected.length) {
                importModalElement.style.display = 'none';
                notify({ tone: 'ok', title: `Imported ${plural(result.new_images, noun)}` });
                return;
            }
            importer.showResult(result.new_images, noun, result.rejected);
            imported = true;
            importSubmitBtn.textContent = 'Done';
        } catch (error) {
            notifyError('Import failed', error, { retry: () => importForm.requestSubmit() });
            importSubmitBtn.textContent = 'Import';
        } finally {
            importSubmitBtn.disabled = false;
        }
    });

    downloadBtn.addEventListener('click', () => {
        const filenames = selectedImageUrls().map(filenameOf);
        void downloadInTray({
            title: `Preparing ${plural(filenames.length, 'image')}`,
            done: `${plural(filenames.length, 'image')} ready`,
            noun: 'Download',
            fallbackName: `${projectName}_images.zip`,
            request: (signal) => api.images.archive(projectName, filenames, signal),
        });
    });

    let selectedFormat: string | null = null;
    exportBtn.addEventListener('click', () => {
        exportModal.style.display = 'flex';
        // The format clips load only now, not with every page that has the dialog.
        queryAll<HTMLVideoElement>('video', exportModal).forEach((clip) => void clip.play().catch(() => {}));
        selectedFormat = null;
        (confirmExportBtn as HTMLInputElement).disabled = true;
        (nextExportBtn as HTMLInputElement).disabled = true;
        formatCards.forEach(card => card.classList.remove('selected'));
        tabLinks[0].click();
        (enableSplitting as HTMLInputElement).checked = true;
        splitCheckboxes.forEach(cb => {
            if (cb.id === 'train-split') {
                (cb as HTMLInputElement).checked = true;
                (cb as HTMLInputElement).disabled = true;
            } else {
                (cb as HTMLInputElement).checked = true;
                (cb as HTMLInputElement).disabled = false;
            }
        });
        ratios = { train: 70, test: 15, val: 15 };
        updateRatioInputs();
        updateRatioControls();
        adjustRatios();
        const selected = selectedImageUrls().length;
        requireId('export-scope').textContent = selected
            ? `Exports the ${selected.toLocaleString()} selected images.`
            : `Exports all ${(imageCounts()?.total ?? 0).toLocaleString()} images. Select some first to export only those.`;
        const counts = imageCounts();
        const pending = counts ? counts.total - counts.done : 0;
        const warningEl = requireId('export-warning');
        warningEl.hidden = pending === 0;
        warningEl.textContent = `${pending.toLocaleString()} image${pending === 1 ? ' is' : 's are'} not annotated yet, or only pre-annotated.`;
    });
    exportCloseBtn.addEventListener('click', () => { exportModal.style.display = 'none'; });
    cancelExportBtn.addEventListener('click', () => { exportModal.style.display = 'none'; });
    nextExportBtn.addEventListener('click', () => {
        tabLinks[1].click();
    });
    backExportBtn.addEventListener('click', () => {
        tabLinks[0].click();
    });
    // The footer follows the step: Next on the formats, Back and Export on the split.
    const showExportStep = (split: boolean) => {
        nextExportBtn.hidden = split;
        backExportBtn.hidden = !split;
        confirmExportBtn.hidden = !split;
    };
    formatCards.forEach(card => {
        card.addEventListener('click', () => {
            formatCards.forEach(c => c.classList.remove('selected'));
            card.classList.add('selected');
            selectedFormat = card.dataset.format;
            (nextExportBtn as HTMLInputElement).disabled = false;
        });
    });
    confirmExportBtn.addEventListener('click', async () => {
        // The button stays disabled until a format is picked.
        if (!selectedFormat) return;
        // The selection, or every image when nothing is selected.
        const imagePaths = selectedImageUrls();
        const splitChoices: string[] = [];
        const splitRatios: Record<string, number> = {};
        if ((enableSplitting as HTMLInputElement).checked) {
            splitCheckboxes.forEach(checkbox => {
                if ((checkbox as HTMLInputElement).checked) {
                    splitChoices.push((checkbox as HTMLInputElement).value);
                    splitRatios[(checkbox as HTMLInputElement).value] = ratios[(checkbox as HTMLInputElement).value];
                }
            });
            if (splitChoices.length === 1 && splitChoices[0] === 'train') {
                splitRatios.train = 100;
            }
        } else {
            splitChoices.push('train');
            splitRatios.train = 100;
        }
        const format = selectedFormat;
        const count = imagePaths.length ? plural(imagePaths.length, 'image') : 'all images';
        const formatName = document.querySelector('.format-card.selected strong')?.textContent ?? format;
        // The export runs in the tray: the page stays usable while it builds.
        exportModal.style.display = 'none';
        void downloadInTray({
            title: `Exporting ${formatName} · ${count}`,
            done: `Exported ${formatName} · ${count}`,
            noun: 'Export',
            fallbackName: `${projectName}_${format}.zip`,
            request: (signal) => api.projects.exportDataset(projectName, {
                format,
                images: imagePaths.length ? imagePaths : undefined,
                split_choices: splitChoices,
                split_ratios: splitRatios,
            }, signal),
        });
    });

    const proposals: ProposalsPage = {
        review: () => {
            switchToGridView();
            document.querySelector<HTMLButtonElement>('.vb-filters [data-status="pre_annotated"]')?.click();
        },
        refresh: () => {
            void reloadImages();
            // The image in view too, unless it holds edits of the annotator's.
            if (currentImageKey && !unsavedEdits(currentEditKey)) void reloadCurrentImage();
        },
    };
    updateKeypointsHint();
    initPreannotationDialog(projectName, proposals);
    // A run started before this page was opened (or reloaded) is still a job on the server.
    void reattachJobs((job) => job.kind === 'preannotate' && job.target === `preannotate:${projectName}`
        ? preannotationView(proposals, null, null, null) : null).catch((): void => undefined);

    const blindTrustModal = requireId('blind-trust-modal');
    const blindTrustForm = requireId<HTMLFormElement>('blind-trust-form');
    const applyButton = blindTrustForm.querySelector<HTMLButtonElement>('button[type="submit"]');
    requireId('ai-blind-trust').addEventListener('click', () => { blindTrustModal.style.display = 'flex'; });
    blindTrustModal.querySelector<HTMLElement>('.close-btn').addEventListener('click', () => {
        blindTrustModal.style.display = 'none';
    });
    blindTrustForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        applyButton.disabled = true;
        applyButton.textContent = 'Accepting\u2026';
        const minConfidence = Number(requireId<HTMLInputElement>('confidence-threshold').value);
        try {
            // One UPDATE server-side: there is no progress to poll for.
            const { accepted } = await api.predictions.accept(projectName, { min_confidence: minConfidence });
            blindTrustModal.style.display = 'none';
            notify({ tone: 'ok', title: `Accepted ${plural(accepted, 'prediction')}` });
            await reloadImages();
        } catch (error) {
            notifyError('Could not accept the predictions', error, { retry: () => blindTrustForm.requestSubmit() });
        } finally {
            applyButton.disabled = false;
            applyButton.textContent = 'Accept';
        }
    });

    window.addEventListener('resize', () => {
        if (currentImage) {
            resizeCanvas();
            observeCanvasContainer();
        }
    });

});

/** Mark the class in hand (a classified image's label) and the selected object's, and keep it in view. */
export function updateClassTags(): void {
    const inHand = activeType.perItem ? selectedLabel : selectedClass;
    for (const tag of classTags()) {
        tag.classList.toggle('selected', tag.dataset.class === inHand);
        tag.classList.toggle('highlighted', tag.dataset.class === selectedAnnotation?.label);
    }
    showPicked(requireId('class-tags-container'));
}
