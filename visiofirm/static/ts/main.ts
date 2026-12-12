import { requireId } from './dom.js';
import {
    classColors,
    currentImage,
    initGlobals,
    isAnnotationLabelHidden,
    selectedAnnotation,
    selectedLabel,
    setAnnotationCache,
    setAnnotations,
    setCurrentImage,
    setSelectedAnnotation,
    setSelectedClass,
    setSelectedLabel,
    setupType,
    toggleHiddenAnnotationLabel,
    updateTagHighlights,
} from './globals.js';
import { initializeGridView, switchToAnnotationView, switchToGridView, sortImages, toggleView } from './viewManagement.js';
import { initToolControls } from './toolControls.js';
import { initAnnotationInteraction } from './annotationInteraction.js';
import { initKeyboardShortcuts } from './keyboardShortcuts.js';
import { initShortcutsSidebar, updateShortcutsNotice } from './shortcutsHelp.js';
import { initSaveHandling } from './saveHandling.js';
import { selectImage, resizeCanvas, observeCanvasContainer, updateAnnotationSummary } from './imageHandling.js';
import { api, downloadResponse } from './api.js';
import { initPreannotationDialog } from './preannotationDialog.js';
import { drawImage } from './annotationDrawing.js';
import { initViewModes, refreshBoxFilters, resetViewMode } from './viewModes.js';
import { pushToUndoStack } from './annotationCore.js';
import { setConfidenceThreshold } from './globals.js';
import { initImportModal } from './importHandler.js';
import { showLoadingOverlay, hideLoadingOverlay } from './spinnerLoader.js';
import { initializeSegmentor } from './sam.js';
import { initAnnotationStyleSettings } from './annotationStyleSettings.js';
import { hslToHex } from './color.js';

function hideLoadingAnimation() {
    const loadingOverlay = document.getElementById('loading-overlay');
    const vfLoader = document.getElementById('vf-loader');
    if (loadingOverlay && vfLoader) {
        loadingOverlay.classList.remove('active');
        vfLoader.classList.remove('active');
    }
}

export function updateAnnotationStatus(imagePath: string, isAnnotated: boolean, isPreannotated: boolean): void {
    const filename = imagePath.split('/').pop();
    const gridCard = document.querySelector<HTMLElement>(`#grid-thumbnails .image-checkbox[data-path="${imagePath}"]`)?.closest<HTMLElement>('.grid-card');
    if (gridCard) {
        const statusSpan = gridCard.querySelector<HTMLElement>('.image-status');
        const checkSpan = gridCard.querySelector<HTMLElement>('.annotated-check');
        gridCard.dataset.annotated = isAnnotated ? 'true' : 'false';
        gridCard.dataset.preannotated = isPreannotated ? 'true' : 'false';
        if (statusSpan) {
            statusSpan.textContent = isAnnotated ? 'Annotated' : (isPreannotated ? 'Pre-Annotated' : 'Not Annotated');
            statusSpan.dataset.annotated = isAnnotated ? 'true' : 'false';
            statusSpan.dataset.preannotated = isPreannotated ? 'true' : 'false';
        }
        if (isAnnotated) {
            if (!checkSpan) {
                const newCheck = document.createElement('span');
                newCheck.className = 'annotated-check';
                newCheck.innerHTML = '<i class="fas fa-check"></i>';
                gridCard.querySelector<HTMLElement>('.card-image-container').appendChild(newCheck);
            }
        } else if (checkSpan) {
            checkSpan.remove();
        }
    }
    const listRow = document.querySelector<HTMLElement>(`#list-table .image-checkbox[data-path="${imagePath}"]`)?.closest('tr');
    if (listRow) {
        listRow.dataset.annotated = isAnnotated ? 'true' : 'false';
        listRow.dataset.preannotated = isPreannotated ? 'true' : 'false';
        const statusCell = listRow.cells[4];
        const annotatorCell = listRow.cells[5];
        if (statusCell) {
            statusCell.textContent = isAnnotated ? 'Annotated' : (isPreannotated ? 'Pre-Annotated' : 'Not Annotated');
            statusCell.dataset.annotated = isAnnotated ? 'true' : 'false';
            statusCell.dataset.preannotated = isPreannotated ? 'true' : 'false';
        }
        if (isAnnotated && annotatorCell) {
            const appConfig = document.getElementById('app-config');
            const currentUserAvatar = appConfig.dataset.currentUserAvatar || '';
            listRow.dataset.annotator = currentUserAvatar;
            annotatorCell.innerHTML = currentUserAvatar ? `<div class="avatar">${currentUserAvatar}</div>` : '-';
        } else if (annotatorCell) {
            listRow.dataset.annotator = 'null';
            annotatorCell.innerHTML = '-';
        }
    }
    const thumbnailRow = document.querySelector<HTMLElement>(`.thumbnail-row[data-id="${filename}"]`);
    if (thumbnailRow) {
        thumbnailRow.dataset.annotated = isAnnotated ? 'true' : 'false';
        thumbnailRow.dataset.preannotated = isPreannotated ? 'true' : 'false';
    }
}

function updateBulkActionsState() {
    const checkboxes = document.querySelectorAll<HTMLElement>('.image-checkbox:checked');
    const hasSelections = checkboxes.length > 0;
    (document.getElementById('download-btn') as HTMLInputElement).disabled = !hasSelections;
    (document.getElementById('delete-images-btn') as HTMLInputElement).disabled = !hasSelections;
    const totalCheckboxes = document.querySelectorAll<HTMLElement>('.image-checkbox').length;
    const selectAllBtn = document.getElementById('select-all-btn');
    if (checkboxes.length === totalCheckboxes && totalCheckboxes > 0) {
        selectAllBtn.innerHTML = '<i class="fas fa-check-square"></i> Deselect All';
    } else {
        selectAllBtn.innerHTML = '<i class="fas fa-check-square"></i> Select All';
    }
}

function generateClassTags() {
    const container = document.getElementById('class-tags-container');
    container.innerHTML = '';

    if (setupType === 'Classification') {
        const left = document.createElement('div');
        left.id = 'available-classes';
        left.className = 'classes-left';

        const right = document.createElement('div');
        right.id = 'selected-classes';
        right.className = 'classes-right';

        container.appendChild(left);
        container.appendChild(right);

        updateClassTags(); // Initial population
    } else {
        // Non-classification: render tags directly
        Object.entries(classColors).forEach(([cls, color]) => {
            const tag = document.createElement('span');
            tag.className = 'class-tag';
            tag.dataset.class = cls;
            // The class colour goes on a swatch rather than flooding the chip:
            // a row of saturated fills is unreadable, and the colour still has
            // to be recognisable on the annotation it marks.
            tag.style.setProperty('--class-colour', color);
            if (isAnnotationLabelHidden(cls)) {
                tag.classList.add('hidden-class-tag');
            }

            const swatch = document.createElement('span');
            swatch.className = 'class-tag-swatch';

            const label = document.createElement('span');
            label.className = 'class-tag-label';
            label.textContent = cls;

            tag.addEventListener('click', () => {
                if (selectedAnnotation) {
                    pushToUndoStack();
                    selectedAnnotation.label = cls;
                    drawImage();
                    updateTagHighlights();
                } else {
                    document.querySelectorAll<HTMLElement>('.class-tag')
                        .forEach(t => t.classList.remove('selected'));
                    tag.classList.add('selected');
                    setSelectedClass(cls);
                }
            });

            const visibilityBtn = document.createElement('button');
            visibilityBtn.type = 'button';
            visibilityBtn.className = 'class-visibility-btn';
            visibilityBtn.title = isAnnotationLabelHidden(cls) ? `Show ${cls}` : `Hide ${cls}`;
            visibilityBtn.innerHTML = `<i class="fas ${isAnnotationLabelHidden(cls) ? 'fa-eye-slash' : 'fa-eye'}"></i>`;
            visibilityBtn.addEventListener('click', (event) => {
                event.stopPropagation();
                const isHidden = toggleHiddenAnnotationLabel(cls);
                if (isHidden && selectedAnnotation?.label === cls) {
                    setSelectedAnnotation(null);
                    updateTagHighlights();
                }
                generateClassTags();
                updateAnnotationSummary();
                drawImage();
                refreshBoxFilters();
            });

            tag.append(swatch, label, visibilityBtn);
            container.appendChild(tag);
        });

        // Select the first tag by default
        if (Object.keys(classColors).length > 0) {
            const firstTag = container.querySelector<HTMLElement>('.class-tag');
            if (firstTag) {
                firstTag.classList.add('selected');
                setSelectedClass(firstTag.dataset.class);
            }
        }
    }

    // 🔍 Attach filtering after tags are rendered
    const searchInput = document.getElementById('class-search-input');
    if (searchInput) {
        searchInput.addEventListener('input', (e) => {
            const search = (e.target as HTMLInputElement).value.toLowerCase();
            document.querySelectorAll<HTMLElement>('#class-tags-container .class-tag').forEach(tag => {
                const text = tag.querySelector<HTMLElement>('.class-tag-label')?.textContent.toLowerCase() || '';
                tag.style.display = text.includes(search) ? 'flex' : 'none';
            });
        });
    }
}

function generateClassColors(classes: string[]): void {
    const goldenAngle = 180 * (3 - Math.sqrt(5));
    classes.forEach((cls, index) => {
        const hue = ((index + 1) * goldenAngle) % 360;
        classColors[cls] = hslToHex(hue, 80 + Math.random() * 10, 50 + Math.random() * 5) + 'FF';
    });
}

function showSuccessModal(message: string): void {
    const modal = document.getElementById('save-modal');
    const saveMessage = modal.querySelector<HTMLElement>('.save-message');
    saveMessage.textContent = message;
    const modalContent = modal.querySelector<HTMLElement>('.modal-content');
    modalContent.classList.add('blue-theme');
    modal.style.display = 'block';
    setTimeout(() => {
        modal.style.display = 'none';
        modalContent.classList.remove('blue-theme');
    }, 3000);
}

document.addEventListener('DOMContentLoaded', function() {
    initGlobals();
    const config = JSON.parse(document.getElementById('app-config').textContent);
    const projectName = config.projectName; 
    const classes = config.classes;
    generateClassColors(classes);
    initAnnotationStyleSettings(config);
    // The view switch only exists on a 3D project's page; on every other
    // setup type the markup is absent and this does nothing.
    initViewModes({
        project: projectName,
        setImage: setCurrentImage,
        redraw: drawImage,
    });
    generateClassTags();
    initializeGridView();
    hideLoadingAnimation();

    function handleCheckboxChange(e: Event) {
        const checkbox = e.target as HTMLInputElement;
        const path = checkbox.dataset.path;
        document.querySelectorAll<HTMLElement>(`.image-checkbox[data-path="${path}"]`).forEach(cb => {
            (cb as HTMLInputElement).checked = checkbox.checked;
        });
        updateBulkActionsState();
    }

    document.querySelectorAll<HTMLElement>('.image-checkbox').forEach(checkbox => {
        checkbox.addEventListener('change', handleCheckboxChange);
        checkbox.addEventListener('click', e => e.stopPropagation());
    });

    document.querySelectorAll<HTMLElement>('#list-table tbody tr').forEach(row => {
        row.addEventListener('click', (e) => {
            if (!(e.target as HTMLInputElement).closest('.image-checkbox')) {
                const img = row.querySelector<HTMLImageElement>('img');
                if (img) switchToAnnotationView(img);
            }
        });
    });

    document.querySelectorAll<HTMLImageElement>('#grid-thumbnails .grid-card img').forEach(img => {
        img.addEventListener('click', (e) => {
            if (!(e.target as HTMLInputElement).closest('.card-checkbox')) {
                switchToAnnotationView(img);
            }
        });
    });

    document.getElementById('viewport-btn-grid').addEventListener('click', () => switchToAnnotationView());
    document.getElementById('viewport-btn-annotation').addEventListener('click', switchToGridView);

    document.querySelectorAll<HTMLElement>('.thumbnail-row').forEach(row => {
        row.addEventListener('click', () => {
            const img = row.querySelector<HTMLImageElement>('img');
            const index = parseInt(row.dataset.index, 10);
            selectImage(img, index);
            resetViewMode(drawImage);
        });
    });

    ['sort-btn', 'sort-btn-annotation'].forEach(btnId => {
        const btn = document.getElementById(btnId);
        if (btn) {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                const dropdownContent = btn.nextElementSibling as HTMLElement | null;
                if (dropdownContent && dropdownContent.classList.contains('dropdown-content')) {
                    // Close other dropdowns
                    document.querySelectorAll<HTMLElement>('.dropdown-content').forEach(d => {
                        if (d !== dropdownContent) d.style.display = 'none';
                    });
                    // Toggle current
                    dropdownContent.style.display = dropdownContent.style.display === 'block' ? 'none' : 'block';
                }
            });
        }
    });

    document.addEventListener('click', (e) => {
        if (!(e.target as HTMLInputElement).closest('.dropdown')) {
            document.querySelectorAll<HTMLElement>('.dropdown-content').forEach(d => d.style.display = 'none');
        }
    });

    document.querySelectorAll<HTMLElement>('.thumbnail-row').forEach(row => {
        row.addEventListener('click', () => {
            const img = row.querySelector<HTMLImageElement>('img');
            const index = parseInt(row.dataset.index, 10);
            if (img && !img.src) {
                img.src = img.dataset.src;
            }
            selectImage(img, index);
            resetViewMode(drawImage);
        });
    });

    document.getElementById('grid-toggle-btn').addEventListener('click', () => toggleView('grid'));
    document.getElementById('list-toggle-btn').addEventListener('click', () => toggleView('list'));

    document.getElementById('delete-images-btn').addEventListener('click', () => {
        const checkedBoxes = document.querySelectorAll<HTMLElement>('.image-checkbox:checked');
        if (checkedBoxes.length === 0) {
            alert('No images selected for deletion');
            return;
        }

        const imageUrls = [...new Set(Array.from(checkedBoxes).map(cb => cb.dataset.path))];

        const deleteModal = document.getElementById('delete-images-confirm-modal');
        const deleteMessage = document.getElementById('delete-images-message');
        deleteMessage.textContent = `Are you sure you want to delete ${imageUrls.length} selected image${imageUrls.length > 1 ? 's' : ''}?`;
        deleteModal.style.display = 'flex';

        document.getElementById('confirm-delete-images').onclick = async () => {
            try {
                await api.images.remove(config.projectName, imageUrls);
                imageUrls.forEach(url => {
                    const filename = url.split('/').pop();
                    document.querySelectorAll<HTMLElement>(`#grid-thumbnails .grid-card .image-checkbox[data-path="${url}"]`)
                        .forEach(cb => cb.closest('.grid-card').remove());
                    document.querySelectorAll<HTMLElement>(`#list-table .image-checkbox[data-path="${url}"]`)
                        .forEach(cb => cb.closest('tr').remove());
                    document.querySelectorAll<HTMLElement>(`.thumbnail-row[data-id="${filename}"]`)
                        .forEach(row => row.remove());
                });

                document.querySelectorAll<HTMLElement>('#grid-thumbnails .grid-card').forEach((card, index) => {
                    const idSpan = card.querySelector<HTMLElement>('.image-id');
                    if (idSpan) idSpan.textContent = String(index);
                });

                document.querySelectorAll<HTMLTableRowElement>('#list-table tbody tr').forEach((row, index) => {
                    const idCell = row.cells[1];
                    if (idCell) idCell.textContent = String(index);
                    row.dataset.id = String(index);
                });

                document.querySelectorAll<HTMLElement>('.thumbnail-row').forEach((row, index) => {
                    const idCell = row.querySelector<HTMLElement>('.thumbnail-id');
                    if (idCell) idCell.textContent = String(index);
                    row.dataset.index = String(index);
                });

                deleteModal.style.display = 'none';
                updateBulkActionsState();

            } catch (error) {
                console.error('Delete error:', error);
                alert('Failed to delete images');
            }
        };

        document.getElementById('cancel-delete-images').onclick = () => {
            deleteModal.style.display = 'none';
        };
        document.getElementById('cancel-delete-images-footer').onclick = () => {
            deleteModal.style.display = 'none';
        };
    });

    if (config.setupType !== 'Classification') {
        initToolControls();
    }
    initAnnotationInteraction();
    initKeyboardShortcuts();
    initShortcutsSidebar();
    updateShortcutsNotice();
    initSaveHandling(updateAnnotationStatus);
    initializeSegmentor();

    const selectAllBtn = document.getElementById('select-all-btn');
    const downloadBtn = document.getElementById('download-btn');
    const deleteBtn = document.getElementById('delete-images-btn');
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

    if (config.setupType !== 'Classification') {
        const confidenceSlider = document.getElementById('confidence-slider') as HTMLInputElement | null;
        const confidenceValue = document.getElementById('confidence-value');
        const hidePredictionBtn = document.getElementById('hide-prediction-btn');
        const menuToggle = document.getElementById('ai-menu-toggle');
        const menuPanel = document.getElementById('ai-menu-panel');
        const menuBadge = document.getElementById('ai-menu-badge');
        let lastConfidenceValue = 0.4;

        // The badge on the closed menu says what is being filtered, so the
        // threshold does not have to be opened to be read.
        const showThreshold = (hidden: boolean) => {
            if (confidenceValue) confidenceValue.textContent = lastConfidenceValue.toFixed(2);
            if (menuBadge) {
                menuBadge.textContent = hidden ? 'hidden' : `\u2265 ${lastConfidenceValue.toFixed(2)}`;
                menuBadge.classList.toggle('is-off', hidden);
            }
        };
        showThreshold(false);

        const setMenuOpen = (open: boolean) => {
            if (!menuToggle || !menuPanel) return;
            menuPanel.hidden = !open;
            menuToggle.setAttribute('aria-expanded', String(open));
        };
        menuToggle?.addEventListener('click', (event) => {
            event.stopPropagation();
            setMenuOpen(menuPanel?.hidden ?? false);
        });
        // Closes on a click anywhere else, or Escape -- but a drag on the
        // slider that ends outside the panel is still the slider's.
        document.addEventListener('pointerdown', (event) => {
            const inside = document.getElementById('ai-menu')?.contains(event.target as Node);
            if (menuPanel && !menuPanel.hidden && !inside) setMenuOpen(false);
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape' && menuPanel && !menuPanel.hidden) {
                setMenuOpen(false);
                menuToggle?.focus();
            }
        });

        if (hidePredictionBtn && confidenceSlider) {
            hidePredictionBtn.addEventListener('click', () => {
                if (confidenceSlider.classList.contains('disabled')) {
                    confidenceSlider.classList.remove('disabled');
                    setConfidenceThreshold(lastConfidenceValue);
                    hidePredictionBtn.textContent = 'Hide Pred.';
                    showThreshold(false);
                } else {
                    lastConfidenceValue = parseFloat(confidenceSlider.value);
                    confidenceSlider.classList.add('disabled');
                    setConfidenceThreshold(1.01);
                    hidePredictionBtn.textContent = 'Show Pred.';
                    showThreshold(true);
                }
                updateAnnotationSummary();
                drawImage();
                refreshBoxFilters();
            });
        }

        if (confidenceSlider) {
            confidenceSlider.addEventListener('input', () => {
                const value = parseFloat(confidenceSlider.value);
                lastConfidenceValue = value;
                setConfidenceThreshold(value);
                showThreshold(false);
                updateAnnotationSummary();
                drawImage();
                refreshBoxFilters();
            });
        }
    }

    document.querySelectorAll<HTMLElement>('.dropdown-content a').forEach(item => {
        item.addEventListener('click', (e) => {
            e.preventDefault();
            sortImages((e.target as HTMLInputElement).dataset.sort);
            (e.target as HTMLElement).closest<HTMLElement>('.dropdown-content')!.style.display = 'none';
        });
    });

    function updateButtonStates() {
        const checkedCount = document.querySelectorAll<HTMLElement>('.image-checkbox:checked').length;
        const isAnyChecked = checkedCount > 0;
        (downloadBtn as HTMLInputElement).disabled = !isAnyChecked;
        (deleteBtn as HTMLInputElement).disabled = !isAnyChecked;
    }

    updateButtonStates();

    tabLinks.forEach(link => {
        link.addEventListener('click', () => {
            const tabId = link.getAttribute('data-tab');
            tabLinks.forEach(l => l.classList.remove('active'));
            link.classList.add('active');
            tabContents.forEach(content => content.classList.remove('active'));
            document.getElementById(tabId).classList.add('active');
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
                requireId<HTMLInputElement>(`${split}-ratio`).value = String(value);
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
            const split = control.dataset.split;
            if (selectedSplits.includes(split) && isEnabled) {
                control.style.display = 'flex';
            } else {
                control.style.display = 'none';
            }
        });

        if (isEnabled) {
            document.querySelector<HTMLElement>('.ratio-control[data-split="train"]').style.display = 'flex';
        }
    }

    function adjustRatios() {
        if (!(enableSplitting as HTMLInputElement).checked) {
            ratios = { train: 100, test: 0, val: 0 };
            updateRatioInputs();
            ratioTotal.textContent = '100';
            ratioError.style.display = 'none';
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
            ratioError.style.display = 'none';
            (document.getElementById('confirm-export') as HTMLInputElement).disabled = false;
            return;
        }

        const total = selectedSplits.reduce((sum, split) => sum + ratios[split], 0);

        ratioTotal.textContent = String(total);

        if (total !== 100) {
            ratioError.style.display = 'flex';
            (document.getElementById('confirm-export') as HTMLInputElement).disabled = true;
        } else {
            ratioError.style.display = 'none';
            (document.getElementById('confirm-export') as HTMLInputElement).disabled = false;
        }
    }

    function updateRatioInputs() {
        for (const split in ratios) {
            requireId<HTMLInputElement>(`${split}-ratio`).value = String(ratios[split]);
            requireId<HTMLInputElement>(`${split}-ratio-value`).value = String(ratios[split]);
        }
    }

    let ratios: Record<string, number> = { train: 70, test: 15, val: 15 };

    selectAllBtn.addEventListener('click', () => {
        const allChecked = document.querySelectorAll<HTMLElement>('.image-checkbox:checked').length === document.querySelectorAll<HTMLElement>('.image-checkbox').length;
        document.querySelectorAll<HTMLElement>('.image-checkbox').forEach(checkbox => {
            (checkbox as HTMLInputElement).checked = !allChecked;
        });
        updateButtonStates();
    });

    document.querySelectorAll<HTMLElement>('.image-checkbox').forEach(checkbox => {
        checkbox.addEventListener('change', updateButtonStates);
    });

    const importModalElement = document.getElementById('import-images-modal');
    const importForm = document.getElementById('import-images-form');
    const importDropZone = document.getElementById('import-images-drop-zone');
    const importFileInput = document.getElementById('import-images-file-input');
    const importFileList = document.getElementById('import-images-file-list');
    const importCloseBtn = document.querySelector<HTMLElement>('.import-close-btn');
    const importCompressMsg = document.getElementById('import-images-compress-message');
    const importProgressContainer = document.getElementById('import-images-progress-container');
    const importBtn = document.getElementById('import-images-btn');
    const importSubmitBtn = importForm.querySelector<HTMLElement>('.create-btn');

    const importModal = initImportModal(
        importModalElement,
        importForm,
        importDropZone,
        importFileInput,
        importFileList,
        importCloseBtn,
        importCompressMsg,
        importProgressContainer,
        importSubmitBtn,
        true
    );

    importBtn.addEventListener('click', () => {
        importModalElement.style.display = 'flex';
        importModal.reset();
        (importSubmitBtn as HTMLInputElement).disabled = true;
    });

    importForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const uploadId = importModal.getStoredUploadId();
        if (!uploadId) {
            alert('Please select at least one image to import');
            return;
        }
        try {
            showLoadingOverlay('Importing images...');

            await api.projects.importUpload(projectName, { upload_id: uploadId });
            importProgressContainer.innerHTML = '<p>Upload complete!</p>';
            setTimeout(() => {
                importModalElement.style.display = 'none';
                location.reload();
            }, 1000);
        } catch (error) {
            alert(`Failed to import images: ${error.message}`);
            importProgressContainer.innerHTML = '';
            importFileList.innerHTML = '';
            importFileList.style.display = 'none';
            importDropZone.querySelector<HTMLElement>('.drop-icon').classList.remove('loaded');
            importCompressMsg.style.display = 'none';
            (importSubmitBtn as HTMLInputElement).disabled = true;
        } finally {
            hideLoadingOverlay();
        }
    });

    const downloadModal = document.getElementById('download-modal');
    const downloadCloseBtn = document.querySelector<HTMLElement>('#download-modal .close-btn');
    const cancelDownloadBtn = document.getElementById('cancel-download');
    const confirmDownloadBtn = document.getElementById('confirm-download');

    downloadBtn.addEventListener('click', () => {
        const selectedCheckboxes = document.querySelectorAll<HTMLElement>('.image-checkbox:checked');
        if (selectedCheckboxes.length === 0) {
            alert('No images selected for download');
            return;
        }
        downloadModal.style.display = 'flex';
    });

    if (downloadCloseBtn) {
        downloadCloseBtn.addEventListener('click', () => {
            downloadModal.style.display = 'none';
        });
    }

    cancelDownloadBtn.addEventListener('click', () => {
        downloadModal.style.display = 'none';
    });

    document.getElementById('download-direct').addEventListener('change', () => {
        document.getElementById('dl-path-container').style.display = 'none';
    });

    document.getElementById('download-path').addEventListener('change', () => {
        document.getElementById('dl-path-container').style.display = 'block';
    });

    confirmDownloadBtn.addEventListener('click', async () => {
        const filenames = [...new Set(Array.from(document.querySelectorAll<HTMLElement>('.image-checkbox:checked')).map(cb => cb.dataset.path.split('/').pop()))];
        showLoadingOverlay('Downloading...');
        try {
            // Always streams to the browser. The old 'save to path' option let
            // the client name a server-side destination, which is an arbitrary
            // write on any install that is not single-user localhost.
            const response = await api.images.archive(projectName, filenames);
            await downloadResponse(response, `${projectName}_images.zip`);
            downloadModal.style.display = 'none';
        } catch (error) {
            alert(`Failed to download images: ${error.message}`);
        } finally {
            hideLoadingOverlay();
        }
    });

    let selectedFormat: string | null = null;
    exportBtn.addEventListener('click', () => {
        exportModal.style.display = 'flex';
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
        const setupType = document.getElementById('app-config').dataset.setupType;
        formatCards.forEach(card => {
            const format = card.dataset.format;
            if ((setupType === "Oriented Bounding Box" && !['CSV', 'YOLO'].includes(format)) ||
                (setupType === "Segmentation" && !['COCO', 'YOLO'].includes(format))) {
                card.style.display = 'none';
            } else {
                card.style.display = 'flex';
            }
        });
        // Check for unannotated images and show warning
        const allCards = document.querySelectorAll<HTMLElement>('.grid-card');
        const hasUnannotated = Array.from(allCards).some(card => card.dataset.annotated === 'false');
        const warningEl = document.getElementById('export-warning');
        if (hasUnannotated && warningEl) {
            warningEl.style.display = 'block';
            warningEl.innerHTML = '⚠️ Warning: Some images are not annotated or only pre-annotated. Consider completing annotations before exporting.';
        } else if (warningEl) {
            warningEl.style.display = 'none';
        }
    });
    exportCloseBtn.addEventListener('click', () => {
        exportModal.style.display = 'none';
        const warningEl = document.getElementById('export-warning');
        if (warningEl) warningEl.style.display = 'none';
    });
    cancelExportBtn.addEventListener('click', () => {
        exportModal.style.display = 'none';
        const warningEl = document.getElementById('export-warning');
        if (warningEl) warningEl.style.display = 'none';
    });
    nextExportBtn.addEventListener('click', () => {
        tabLinks[1].click();
    });
    backExportBtn.addEventListener('click', () => {
        tabLinks[0].click();
    });
    formatCards.forEach(card => {
        card.addEventListener('click', () => {
            formatCards.forEach(c => c.classList.remove('selected'));
            card.classList.add('selected');
            selectedFormat = card.dataset.format;
            (nextExportBtn as HTMLInputElement).disabled = false;
        });
    });
    document.getElementById('export-download').addEventListener('change', () => {
        document.getElementById('export-path-container').style.display = 'none';
    });
    document.getElementById('export-path').addEventListener('change', () => {
        document.getElementById('export-path-container').style.display = 'block';
    });
    confirmExportBtn.addEventListener('click', async () => {
        if (!selectedFormat) {
            alert('Please select an export format');
            return;
        }
        const selectedCheckboxes = document.querySelectorAll<HTMLElement>('.image-checkbox:checked');
        const imagePaths = Array.from(selectedCheckboxes).map(cb => cb.dataset.path);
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
                images: imagePaths,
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

    document.querySelectorAll<HTMLImageElement>('#grid-thumbnails .grid-card img.lazy-load').forEach(img => {
        img.addEventListener('click', (e) => {
            if (!(e.target as HTMLInputElement).closest('.card-checkbox')) {
                switchToAnnotationView(img);
            }
        });
    });

    document.querySelectorAll<HTMLImageElement>('#list-table tbody tr img.lazy-load').forEach(img => {
        img.addEventListener('click', (e) => {
            if (!(e.target as HTMLInputElement).closest('.image-checkbox')) {
                switchToAnnotationView(img);
            }
        });
    });

    document.querySelectorAll<HTMLImageElement>('.thumbnail-row img.lazy-load').forEach((img, index) => {
        img.addEventListener('click', () => {
            selectImage(img, index);
            resetViewMode(drawImage);
        });
    });

    initPreannotationDialog(projectName, config.setupType, classes ?? [], showSuccessModal);

    const blindTrustBtn = document.getElementById('ai-blind-trust');
    const blindTrustModal = document.getElementById('blind-trust-modal');
    const blindTrustForm = document.getElementById('blind-trust-form');
    const blindTrustCloseBtn = blindTrustModal.querySelector<HTMLElement>('.close-btn');

    function updateBlindTrustUI(status: 'running' | 'completed' | 'not_started') {
        const applyButton = blindTrustForm.querySelector<HTMLElement>('.create-btn');

        if (status === 'running') {
            (applyButton as HTMLInputElement).disabled = true;
            applyButton.textContent = 'Processing...';
        } else {
            (applyButton as HTMLInputElement).disabled = false;
            applyButton.textContent = 'Apply';
        }
    }

    blindTrustBtn.addEventListener('click', async () => {
        blindTrustModal.style.display = 'flex';
        try {
            updateBlindTrustUI('not_started');
        } catch (error) {
            console.error('Could not prepare Blind Trust:', error.message);
        }
    });

    blindTrustCloseBtn.addEventListener('click', () => {
        blindTrustModal.style.display = 'none';
    });

    blindTrustForm.addEventListener('submit', async (e) => {
        e.preventDefault();

        const applyButton = blindTrustForm.querySelector<HTMLElement>('.create-btn');
        (applyButton as HTMLInputElement).disabled = true;
        applyButton.textContent = 'Processing...';
        const minConfidence = Number((document.getElementById('confidence-threshold') as HTMLInputElement).value);
        try {
            // Accepting predictions is one UPDATE server-side, so there is no
            // intermediate progress to poll for.
            const { accepted } = await api.predictions.accept(projectName, {
                min_confidence: minConfidence,
            });
            updateBlindTrustUI('completed');
            showSuccessModal(`Blind Trust accepted ${accepted} annotations`);
            blindTrustModal.style.display = 'none';
            setTimeout(() => location.reload(), 3000);
        } catch (error) {
            alert(`Error running Blind Trust: ${error.message}`);
            updateBlindTrustUI('not_started');
        }
    });

    window.addEventListener('resize', () => {
        if (currentImage) {
            resizeCanvas();
            observeCanvasContainer();
        }
    });

    setAnnotationCache({});
    console.log('Annotation Cache Cleared on Load');

    function addSparkles() {
        const sparkle = document.createElement('span');
        sparkle.className = 'sparkle';
        sparkle.style.left = `${Math.random() * 100}%`;
        sparkle.style.animationDelay = `${Math.random() * 1}s`;
        document.getElementById('ai-preannotator-btn')?.appendChild(sparkle);
        setTimeout(() => sparkle.remove(), 2000);
    }

    setInterval(addSparkles, 500);
});

export function updateClassTags() {
    if (setupType !== 'Classification') return;
    const container = document.getElementById('class-tags-container');
    if (!container) return;

    const left = document.getElementById('available-classes');
    const right = document.getElementById('selected-classes');
    if (!left || !right) return;

    left.innerHTML = '';
    right.innerHTML = '';

    const available = Object.keys(classColors).filter(cls => cls !== selectedLabel);
    available.forEach(cls => {
        const tag = document.createElement('span');
        tag.className = 'class-tag';
        tag.dataset.class = cls;
        tag.style.backgroundColor = classColors[cls];
        tag.textContent = cls;

        const plus = document.createElement('button');
        plus.textContent = '+';
        plus.className = 'add-btn';
        plus.addEventListener('click', () => {
            pushToUndoStack();
            setSelectedLabel(cls);
            updateClassTags();
            setAnnotations([{ type: 'classification', label: cls, rotation: 0, isPreannotation: false }]);
            drawImage(); // Redraw if needed, though no visual annotations
        });
        tag.appendChild(plus);
        left.appendChild(tag);
    });

    if (selectedLabel) {
        const tag = document.createElement('span');
        tag.className = 'class-tag selected-label';
        tag.dataset.class = selectedLabel;
        tag.style.backgroundColor = classColors[selectedLabel];
        tag.textContent = selectedLabel;

        const minus = document.createElement('button');
        minus.textContent = '-';
        minus.className = 'remove-btn';
        minus.addEventListener('click', () => {
            pushToUndoStack();
            setSelectedLabel(null);
            updateClassTags();
            setAnnotations([]);
            drawImage();
        });
        tag.appendChild(minus);
        right.appendChild(tag);
    }
}
