import { isTypingTarget, plural, queryAll, requireId } from './dom.js';
import { bindLabelSearch, filterLabels } from './labelSearch.js';
import {
    classColors,
    currentImage,
    currentImageIndex,
    currentImageKey,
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
    setupType,
    toggleHiddenAnnotationLabel,
    updateTagHighlights,
} from './globals.js';
import { switchToAnnotationView, switchToGridView } from './viewManagement.js';
import { clearSelection, imageCounts, initImageBrowser, reloadImages, selectedImageUrls } from './imageBrowser.js';
import { initToolControls } from './toolControls.js';
import { initMaskEditor } from './maskEditor.js';
import { initAnnotationInteraction } from './annotationInteraction.js';
import { initKeyboardShortcuts } from './keyboardShortcuts.js';
import { initShortcutsHelp } from './shortcutsHelp.js';
import { initSaveHandling, showBanner } from './saveHandling.js';
import { selectImage, resizeCanvas, observeCanvasContainer } from './imageHandling.js';
import { initPredictionFilter, updateAnnotationSummary } from './predictionFilter.js';
import { api, downloadResponse } from './api.js';
import { initPreannotationDialog } from './preannotationDialog.js';
import { drawImage } from './annotationDrawing.js';
import { initViewModes, refreshBoxFilters, resetViewMode } from './viewModes.js';
import { pushToUndoStack } from './annotationCore.js';
import { createImporter } from './importHandler.js';
import { showLoadingOverlay, hideLoadingOverlay } from './spinnerLoader.js';
import { mountDisplayPopover } from './preferences.js';
import { inkOn, normalizeHex } from './color.js';
import { bindSlider, setSlider } from './slider.js';

function generateClassTags() {
    const container = document.getElementById('class-tags-container');
    container.innerHTML = '';

    // One compact button per label, filled with the label's colour so it can
    // be matched to the boxes at a glance. 1-9 pick the first nine.
    const classification = setupType === 'Classification';
    Object.entries(classColors).forEach(([cls, color], index) => {
        const hidden = isAnnotationLabelHidden(cls);
        const tag = document.createElement('div');
        tag.className = 'class-tag';
        tag.classList.toggle('hidden-class-tag', hidden);
        tag.classList.toggle('selected', cls === (classification ? selectedLabel : selectedClass));
        tag.dataset.class = cls;
        tag.style.setProperty('--class-colour', normalizeHex(color));
        tag.style.setProperty('--class-ink', inkOn(color));

        const pick = document.createElement('button');
        pick.type = 'button';
        pick.className = 'class-tag-label';
        pick.textContent = cls;
        pick.title = index < 9 ? `${cls} (${index + 1})` : cls;
        pick.addEventListener('click', () => chooseClass(cls));

        const visibilityBtn = document.createElement('button');
        visibilityBtn.type = 'button';
        visibilityBtn.className = 'class-visibility-btn';
        visibilityBtn.title = hidden ? `Show ${cls}` : `Hide ${cls}`;
        visibilityBtn.setAttribute('aria-label', visibilityBtn.title);
        visibilityBtn.innerHTML = `<i class="fas ${hidden ? 'fa-eye-slash' : 'fa-eye'}" aria-hidden="true"></i>`;
        visibilityBtn.addEventListener('click', () => {
            const isHidden = toggleHiddenAnnotationLabel(cls);
            if (isHidden && selectedAnnotation?.label === cls) {
                setSelectedAnnotation(null);
                updateTagHighlights();
            }
            generateClassTags();
            filterClassTags();
            updateAnnotationSummary();
            drawImage();
            refreshBoxFilters();
        });

        tag.append(pick);
        if (index < 9) {
            const key = document.createElement('kbd');
            key.textContent = String(index + 1);
            key.setAttribute('aria-hidden', 'true');
            tag.append(key);
        }
        // A classification has no shapes to hide.
        if (!classification) tag.append(visibilityBtn);
        container.appendChild(tag);
    });
}

/**
 * Pick a label: relabel the selected annotation, or set the class the next
 * one is drawn with.
 */
function chooseClass(cls: string): void {
    if (setupType === 'Classification') {
        // One label per image: picking it again takes it off.
        pushToUndoStack();
        const label = selectedLabel === cls ? null : cls;
        setSelectedLabel(label);
        setAnnotations(label ? [{ type: 'classification', label, rotation: 0, isPreannotation: false }] : []);
        updateClassTags();
        drawImage();
        return;
    }
    if (selectedAnnotation) {
        pushToUndoStack();
        selectedAnnotation.label = cls;
        drawImage();
        updateTagHighlights();
        return;
    }
    setSelectedClass(cls);
    document.querySelectorAll<HTMLElement>('#class-tags-container .class-tag')
        .forEach(t => t.classList.toggle('selected', t.dataset.class === cls));
}

const classTags = () => queryAll('#class-tags-container .class-tag');

/** Show only the labels matching the search box. */
function filterClassTags(): void {
    filterLabels(requireId<HTMLInputElement>('class-search-input'), classTags());
}

/** The label search, and 1-9 to pick a label. */
function initClassSearch(): void {
    bindLabelSearch(requireId<HTMLInputElement>('class-search-input'), classTags, tag => chooseClass(tag.dataset.class));
    // 1-9 pick a label while the editor has the keyboard.
    document.addEventListener('keydown', (event) => {
        if (isTypingTarget(event.target) || event.ctrlKey || event.altKey || event.metaKey) return;
        if (!requireId('annotation-view').classList.contains('show') || !/^[1-9]$/.test(event.key)) return;
        const cls = Object.keys(classColors)[Number(event.key) - 1];
        if (cls) chooseClass(cls);
    });
}

/**
 * The assistant panel changed annotations on the server. The open image keeps
 * its local copy (it may hold unsaved edits), so offer a reload rather than
 * overwrite it.
 */
function watchAssistantChanges(): void {
    let notice: HTMLElement | null = null;
    let pending: number | undefined;
    window.addEventListener('vf:annotations-changed', () => {
        // The browser shows each image's status: re-read it, once per burst
        // of changes (a run touches many images in a row).
        window.clearTimeout(pending);
        pending = window.setTimeout((): void => { void reloadImages(); }, 500);
        if (!currentImageKey || notice) return;
        notice = document.createElement('div');
        notice.className = 'vf-flash vf-flash-note vf-assistant-notice';
        notice.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:950;display:flex;gap:10px;align-items:center;box-shadow:var(--vf-shadow-md)';
        notice.textContent = 'The assistant changed annotations. ';
        const reload = document.createElement('button');
        reload.className = 'vf-btn vf-btn--primary';
        reload.textContent = 'Reload this image';
        reload.addEventListener('click', () => {
            void selectImage(currentImageKey, currentImageIndex, { fresh: true });
            notice?.remove();
            notice = null;
        });
        const dismiss = document.createElement('button');
        dismiss.className = 'vf-btn vf-btn--ghost';
        dismiss.textContent = 'Keep mine';
        dismiss.addEventListener('click', () => { notice?.remove(); notice = null; });
        notice.append(reload, dismiss);
        document.body.append(notice);
    });
}

document.addEventListener('DOMContentLoaded', function() {
    initGlobals();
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
    initClassSearch();
    switchToGridView();

    const downloadBtn = requireId<HTMLButtonElement>('download-btn');
    const deleteBtn = requireId<HTMLButtonElement>('delete-images-btn');
    initImageBrowser(projectName, switchToAnnotationView, (count) => {
        downloadBtn.disabled = deleteBtn.disabled = count === 0;
        const selectAll = requireId<HTMLInputElement>('select-all-btn');
        selectAll.checked = count > 0;
        requireId('selection-count').textContent = count ? `${count.toLocaleString()} selected` : 'Select all';
    });
    requireId('viewport-btn-grid').addEventListener('click', () => switchToAnnotationView());
    requireId('viewport-btn-annotation').addEventListener('click', switchToGridView);
    requireId('image-strip').addEventListener('click', () => resetViewMode(drawImage));

    deleteBtn.addEventListener('click', () => {
        const imageUrls = selectedImageUrls();
        const deleteModal = requireId('delete-images-confirm-modal');
        requireId('delete-images-message').textContent =
            `Delete ${imageUrls.length.toLocaleString()} image${imageUrls.length > 1 ? 's' : ''} and their annotations? This cannot be undone.`;
        deleteModal.style.display = 'flex';
        requireId('confirm-delete-images').onclick = async () => {
            try {
                await api.images.remove(projectName, imageUrls);
                deleteModal.style.display = 'none';
                clearSelection();
                await reloadImages();
            } catch (error) {
                alert(`Failed to delete images: ${error.message}`);
            }
        };
        requireId('cancel-delete-images').onclick = () => { deleteModal.style.display = 'none'; };
        requireId('cancel-delete-images-footer').onclick = () => { deleteModal.style.display = 'none'; };
    });

    if (setupType !== 'Classification') {
        initToolControls();
    }
    if (setupType === 'Semantic Segmentation') initMaskEditor();
    initAnnotationInteraction();
    initKeyboardShortcuts();
    initShortcutsHelp();
    initSaveHandling();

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
            tabLinks.forEach(l => l.classList.remove('active'));
            link.classList.add('active');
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
        '.ratio-control input[type="range"], .ratio-control input[type="number"]',
    ).forEach(input => {
        input.addEventListener('input', () => {
            const control = input.closest<HTMLElement>('.ratio-control');
            const split = control?.dataset.split;
            if (!split) return;
            const value = parseInt(input.value);

            if (input.type === 'range') {
                requireId<HTMLInputElement>(`${split}-ratio-value`).value = String(value);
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
            requireId<HTMLInputElement>(`${split}-ratio-value`).value = String(ratios[split]);
        }
    }

    let ratios: Record<string, number> = { train: 70, test: 15, val: 15 };

    const importModalElement = requireId('import-images-modal');
    const importForm = requireId<HTMLFormElement>('import-images-form');
    const importSubmitBtn = importForm.querySelector<HTMLButtonElement>('button[type="submit"]');
    const importer = createImporter(requireId('import-images-zone'), (ready) => {
        importSubmitBtn.disabled = !ready;
    });
    const scenes = setupType === '3D Scene';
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
                showBanner(`Imported ${plural(result.new_images, noun)}`, true);
                return;
            }
            importer.showResult(result.new_images, noun, result.rejected);
            imported = true;
            importSubmitBtn.textContent = 'Done';
        } catch (error) {
            alert(`Import failed: ${error.message}`);
            importSubmitBtn.textContent = 'Import';
        } finally {
            importSubmitBtn.disabled = false;
        }
    });

    downloadBtn.addEventListener('click', async () => {
        const filenames = selectedImageUrls().map(url => decodeURIComponent(url.split('/').pop()));
        showLoadingOverlay('Preparing the download\u2026');
        try {
            const response = await api.images.archive(projectName, filenames);
            await downloadResponse(response, `${projectName}_images.zip`);
        } catch (error) {
            alert(`Failed to download images: ${error.message}`);
        } finally {
            hideLoadingOverlay();
        }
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
        if (!selectedFormat) {
            alert('Please select an export format');
            return;
        }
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
        showLoadingOverlay('Exporting...');
        try {
            const response = await api.projects.exportDataset(projectName, {
                format: selectedFormat,
                images: imagePaths.length ? imagePaths : undefined,
                split_choices: splitChoices,
                split_ratios: splitRatios,
            });
            await downloadResponse(response, `${projectName}_${selectedFormat}.zip`);
            exportModal.style.display = 'none';
        } catch (error) {
            alert(`Export failed: ${error instanceof Error ? error.message : String(error)}`);
        } finally {
            hideLoadingOverlay();
        }
    });

    initPreannotationDialog(projectName, setupType, Object.keys(classColors), (message) => showBanner(message, true));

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
            showBanner(`Accepted ${accepted.toLocaleString()} predictions`, true);
            await reloadImages();
        } catch (error) {
            alert(`Could not accept predictions: ${error.message}`);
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

/** Mark the label a classified image carries. */
export function updateClassTags(): void {
    document.querySelectorAll<HTMLElement>('#class-tags-container .class-tag')
        .forEach(t => t.classList.toggle('selected', t.dataset.class === selectedLabel));
}
