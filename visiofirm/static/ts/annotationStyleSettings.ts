import { byId, requireId } from './dom.js';
import { api } from './api.js';
import { drawImage } from './annotationDrawing.js';
import {
    getCurrentStyleConfig,
    getDefaultStyleConfig,
    getResolvedClassStyle,
    normalizeStyleConfig,
    setCurrentStyleConfig,
} from './annotationStyles.js';

function clone(value) {
    return typeof structuredClone === 'function'
        ? structuredClone(value)
        : JSON.parse(JSON.stringify(value));
}

function hexToRgba(hex, opacity) {
    const safeHex = `${hex}`.slice(0, 7);
    const r = parseInt(safeHex.slice(1, 3), 16);
    const g = parseInt(safeHex.slice(3, 5), 16);
    const b = parseInt(safeHex.slice(5, 7), 16);
    return `rgba(${r}, ${g}, ${b}, ${opacity})`;
}

export function initAnnotationStyleSettings(config) {
    const openBtn = document.getElementById('annotation-style-settings-btn');
    const modal = document.getElementById('annotation-style-modal');
    if (!openBtn || !modal) return;

    const classes = Array.isArray(config.classes) ? config.classes : [];
    let draftConfig = normalizeStyleConfig(config.annotationStyleConfig, classes);
    setCurrentStyleConfig(draftConfig, classes);

    const closeBtn = document.getElementById('annotation-style-close-btn');
    const saveBtn = document.getElementById('annotation-style-save-btn');
    const resetBtn = document.getElementById('annotation-style-reset-btn');
    const errorBox = document.getElementById('annotation-style-error');
    const jsonEditor = byId<HTMLTextAreaElement>('annotation-style-json-editor');
    const classRows = document.getElementById('annotation-style-class-rows');
    const defaultRenderMode = requireId<HTMLInputElement>('style-default-render-mode');
    const defaultStrokeWidth = requireId<HTMLInputElement>('style-default-stroke-width');
    const defaultFillOpacity = requireId<HTMLInputElement>('style-default-fill-opacity');
    const selectedStrokeWidth = requireId<HTMLInputElement>('style-selected-stroke-width');
    const selectedStrokeColor = requireId<HTMLInputElement>('style-selected-stroke-color');
    const preannotationFillOpacity = requireId<HTMLInputElement>('style-preannotation-fill-opacity');
    const tabButtons = Array.from(document.querySelectorAll<HTMLElement>('.style-tab-btn'));
    const tabPanels = Array.from(document.querySelectorAll<HTMLElement>('.style-tab-panel'));

    function setError(message = '') {
        errorBox.textContent = message;
        errorBox.style.display = message ? 'block' : 'none';
    }

    function updateJsonEditor() {
        jsonEditor.value = JSON.stringify(draftConfig, null, 2);
    }

    /** One input of a class's style row. Absent means the markup is wrong. */
    function requireField<T extends HTMLElement = HTMLInputElement>(
        row: HTMLElement, selector: string,
    ): T {
        const field = row.querySelector<T>(selector);
        if (!field) throw new Error(`Style row is missing ${selector}`);
        return field;
    }

    function updateColorFieldPreview(input: HTMLInputElement) {
        const field = input.closest<HTMLElement>('.style-color-field');
        if (!field) return;
        field.style.setProperty('--style-color-preview', input.value);
    }

    function updatePreview(row: HTMLElement, cls: string) {
        const style = getResolvedClassStyle(cls);
        const preview = row.querySelector<HTMLElement>('.style-preview-outline');
        if (!preview) return;
        preview.style.border = `${style.strokeWidth}px solid ${style.strokeColor}`;
        preview.style.background = style.renderMode === 'outline'
            ? 'transparent'
            : hexToRgba(style.fillColor, style.fillOpacity);
        if (style.renderMode === 'fill') {
            preview.style.borderColor = 'transparent';
        }
    }

    function refreshResolvedStyles() {
        setCurrentStyleConfig(draftConfig, classes);
        classRows.querySelectorAll<HTMLElement>('tr').forEach(row => updatePreview(row, row.dataset.className));
    }

    function syncGlobalInputs() {
        (defaultRenderMode as HTMLInputElement).value = draftConfig.defaults.render_mode;
        (defaultStrokeWidth as HTMLInputElement).value = draftConfig.defaults.stroke_width;
        (defaultFillOpacity as HTMLInputElement).value = draftConfig.defaults.fill_opacity;
        (selectedStrokeWidth as HTMLInputElement).value = draftConfig.selected.stroke_width;
        (selectedStrokeColor as HTMLInputElement).value = draftConfig.selected.stroke_color;
        (preannotationFillOpacity as HTMLInputElement).value = draftConfig.preannotation.fill_opacity;
    }

    function attachRowHandlers(row: HTMLElement, cls: string) {
        requireField(row, '[data-field="stroke_color"]').addEventListener('input', e => {
            draftConfig.classes[cls] = draftConfig.classes[cls] || {};
            draftConfig.classes[cls].stroke_color = (e.target as HTMLInputElement).value;
            updateColorFieldPreview(e.target as HTMLInputElement);
            refreshResolvedStyles();
            updateJsonEditor();
        });
        requireField(row, '[data-field="fill_color"]').addEventListener('input', e => {
            draftConfig.classes[cls] = draftConfig.classes[cls] || {};
            draftConfig.classes[cls].fill_color = (e.target as HTMLInputElement).value;
            updateColorFieldPreview(e.target as HTMLInputElement);
            refreshResolvedStyles();
            updateJsonEditor();
        });
        requireField(row, '[data-field="stroke_width"]').addEventListener('input', e => {
            draftConfig.classes[cls] = draftConfig.classes[cls] || {};
            draftConfig.classes[cls].stroke_width = Number((e.target as HTMLInputElement).value);
            refreshResolvedStyles();
            updateJsonEditor();
        });
        requireField(row, '[data-field="fill_opacity"]').addEventListener('input', e => {
            draftConfig.classes[cls] = draftConfig.classes[cls] || {};
            draftConfig.classes[cls].fill_opacity = Number((e.target as HTMLInputElement).value);
            refreshResolvedStyles();
            updateJsonEditor();
        });
        requireField(row, '[data-field="render_mode"]').addEventListener('change', e => {
            draftConfig.classes[cls] = draftConfig.classes[cls] || {};
            draftConfig.classes[cls].render_mode = (e.target as HTMLInputElement).value;
            refreshResolvedStyles();
            updateJsonEditor();
        });
    }

    function renderClassRows() {
        classRows.innerHTML = '';
        classes.forEach(cls => {
            const style = getResolvedClassStyle(cls);
            const row = document.createElement('tr');
            row.dataset.className = cls;
            row.innerHTML = `
                <td>${cls}</td>
                <td>
                    <label class="style-color-field style-color-field-stroke" style="--style-color-preview: ${style.strokeColor};">
                        <span class="style-color-preview" aria-hidden="true"></span>
                        <input data-field="stroke_color" type="color" value="${style.strokeColor}">
                    </label>
                </td>
                <td>
                    <label class="style-color-field style-color-field-fill" style="--style-color-preview: ${style.fillColor};">
                        <span class="style-color-preview" aria-hidden="true"></span>
                        <input data-field="fill_color" type="color" value="${style.fillColor}">
                    </label>
                </td>
                <td><input data-field="stroke_width" type="number" min="1" max="24" step="1" value="${style.strokeWidth}"></td>
                <td><input data-field="fill_opacity" type="number" min="0" max="1" step="0.01" value="${style.fillOpacity}"></td>
                <td>
                    <select data-field="render_mode">
                        <option value="outline"${style.renderMode === 'outline' ? ' selected' : ''}>Outline</option>
                        <option value="fill"${style.renderMode === 'fill' ? ' selected' : ''}>Fill</option>
                        <option value="outline_fill"${style.renderMode === 'outline_fill' ? ' selected' : ''}>Both</option>
                    </select>
                </td>
                <td>
                    <div class="style-preview-box">
                        <div class="style-preview-outline"></div>
                    </div>
                </td>
            `;
            classRows.appendChild(row);
            attachRowHandlers(row, cls);
            updatePreview(row, cls);
        });
    }

    function renderVisualEditor() {
        refreshResolvedStyles();
        syncGlobalInputs();
        updateColorFieldPreview(selectedStrokeColor);
        renderClassRows();
        updateJsonEditor();
    }

    function parseJsonEditor() {
        try {
            draftConfig = normalizeStyleConfig(JSON.parse(jsonEditor.value), classes);
            setError('');
            renderVisualEditor();
            return true;
        } catch (error) {
            setError(`Invalid JSON: ${error.message}`);
            return false;
        }
    }

    function switchTab(tabName) {
        if (tabName === 'visual' && !parseJsonEditor()) return;
        if (tabName === 'json') updateJsonEditor();
        tabButtons.forEach(btn => btn.classList.toggle('active', btn.dataset.styleTab === tabName));
        tabPanels.forEach(panel => panel.classList.toggle('active', panel.dataset.stylePanel === tabName));
    }

    defaultRenderMode.addEventListener('change', e => {
        draftConfig.defaults.render_mode = (e.target as HTMLInputElement).value;
        renderVisualEditor();
    });
    defaultStrokeWidth.addEventListener('input', e => {
        draftConfig.defaults.stroke_width = Number((e.target as HTMLInputElement).value);
        renderVisualEditor();
    });
    defaultFillOpacity.addEventListener('input', e => {
        draftConfig.defaults.fill_opacity = Number((e.target as HTMLInputElement).value);
        renderVisualEditor();
    });
    selectedStrokeWidth.addEventListener('input', e => {
        draftConfig.selected.stroke_width = Number((e.target as HTMLInputElement).value);
        updateJsonEditor();
    });
    selectedStrokeColor.addEventListener('input', e => {
        draftConfig.selected.stroke_color = (e.target as HTMLInputElement).value;
        updateColorFieldPreview(e.target as HTMLInputElement);
        updateJsonEditor();
    });
    preannotationFillOpacity.addEventListener('input', e => {
        draftConfig.preannotation.fill_opacity = Number((e.target as HTMLInputElement).value);
        updateJsonEditor();
    });

    tabButtons.forEach(btn => btn.addEventListener('click', () => switchTab(btn.dataset.styleTab)));

    resetBtn.addEventListener('click', () => {
        draftConfig = normalizeStyleConfig(getDefaultStyleConfig(), classes);
        renderVisualEditor();
    });

    openBtn.addEventListener('click', () => {
        draftConfig = normalizeStyleConfig(config.annotationStyleConfig || getCurrentStyleConfig(), classes);
        renderVisualEditor();
        setError('');
        switchTab('visual');
        updateColorFieldPreview(selectedStrokeColor);
        modal.style.display = 'flex';
    });

    function closeModal() {
        modal.style.display = 'none';
        setError('');
    }

    closeBtn.addEventListener('click', closeModal);
    modal.addEventListener('click', e => {
        if (e.target === modal) closeModal();
    });

    saveBtn.addEventListener('click', async () => {
        const jsonPanelVisible = document.querySelector<HTMLElement>('.style-tab-panel.active')?.dataset.stylePanel === 'json';
        if (jsonPanelVisible && !parseJsonEditor()) return;

        (saveBtn as HTMLInputElement).disabled = true;
        setError('');
        try {
            await api.projects.setStyle(config.projectName, draftConfig);
            config.annotationStyleConfig = clone(draftConfig);
            setCurrentStyleConfig(draftConfig, classes);
            drawImage();
            closeModal();
        } catch (error) {
            setError(error.message);
        } finally {
            (saveBtn as HTMLInputElement).disabled = false;
        }
    });
}
