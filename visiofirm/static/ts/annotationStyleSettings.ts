import { byId, requireId } from './dom.js';
import { api } from './api.js';
import { drawImage } from './annotationDrawing.js';
import { hexToRgba } from './color.js';
import {
    getCurrentStyleConfig,
    getDefaultStyleConfig,
    getResolvedClassStyle,
    isRenderMode,
    normalizeStyleConfig,
    setCurrentStyleConfig,
    type ClassStyle,
} from './annotationStyles.js';
import type { AppConfig } from './types.js';

/** The per-class inputs, by the setting each one writes. */
const CLASS_FIELDS = ['stroke_color', 'fill_color', 'stroke_width', 'fill_opacity', 'render_mode'] as const;

/** ``style`` with the setting an input names set from that input's value. */
function withField(style: ClassStyle, field: (typeof CLASS_FIELDS)[number], value: string): ClassStyle {
    switch (field) {
        case 'stroke_color': return { ...style, stroke_color: value };
        case 'fill_color': return { ...style, fill_color: value };
        case 'stroke_width': return { ...style, stroke_width: Number(value) };
        case 'fill_opacity': return { ...style, fill_opacity: Number(value) };
        case 'render_mode': return isRenderMode(value) ? { ...style, render_mode: value } : style;
    }
}

export function initAnnotationStyleSettings(config: AppConfig): void {
    const openBtn = document.getElementById('annotation-style-settings-btn');
    const modal = document.getElementById('annotation-style-modal');
    if (!openBtn || !modal) return;

    const classes = config.classes ?? [];
    let draftConfig = normalizeStyleConfig(config.annotationStyleConfig, classes);
    setCurrentStyleConfig(draftConfig, classes);

    const closeBtn = document.getElementById('annotation-style-close-btn');
    const saveBtn = requireId<HTMLButtonElement>('annotation-style-save-btn');
    const resetBtn = document.getElementById('annotation-style-reset-btn');
    const errorBox = document.getElementById('annotation-style-error');
    const jsonEditor = byId<HTMLTextAreaElement>('annotation-style-json-editor');
    const classRows = document.getElementById('annotation-style-class-rows');
    const defaultRenderMode = requireId<HTMLSelectElement>('style-default-render-mode');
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
        defaultRenderMode.value = draftConfig.defaults.render_mode;
        defaultStrokeWidth.value = String(draftConfig.defaults.stroke_width);
        defaultFillOpacity.value = String(draftConfig.defaults.fill_opacity);
        selectedStrokeWidth.value = String(draftConfig.selected.stroke_width);
        selectedStrokeColor.value = draftConfig.selected.stroke_color;
        preannotationFillOpacity.value = String(draftConfig.preannotation.fill_opacity);
    }

    function attachRowHandlers(row: HTMLElement, cls: string) {
        for (const field of CLASS_FIELDS) {
            const input = requireField<HTMLInputElement | HTMLSelectElement>(row, `[data-field="${field}"]`);
            input.addEventListener(field === 'render_mode' ? 'change' : 'input', () => {
                draftConfig.classes[cls] = withField(draftConfig.classes[cls] ?? {}, field, input.value);
                if (input instanceof HTMLInputElement && input.type === 'color') updateColorFieldPreview(input);
                refreshResolvedStyles();
                updateJsonEditor();
            });
        }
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
            setError(`Invalid JSON: ${error instanceof Error ? error.message : String(error)}`);
            return false;
        }
    }

    function switchTab(tabName: string | undefined) {
        if (tabName === 'visual' && !parseJsonEditor()) return;
        if (tabName === 'json') updateJsonEditor();
        tabButtons.forEach(btn => btn.classList.toggle('active', btn.dataset.styleTab === tabName));
        tabPanels.forEach(panel => panel.classList.toggle('active', panel.dataset.stylePanel === tabName));
    }

    defaultRenderMode.addEventListener('change', () => {
        if (isRenderMode(defaultRenderMode.value)) draftConfig.defaults.render_mode = defaultRenderMode.value;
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
        draftConfig = normalizeStyleConfig(config.annotationStyleConfig ?? getCurrentStyleConfig(), classes);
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

        saveBtn.disabled = true;
        setError('');
        try {
            await api.projects.setStyle(config.projectName, draftConfig);
            config.annotationStyleConfig = structuredClone(draftConfig);
            setCurrentStyleConfig(draftConfig, classes);
            drawImage();
            closeModal();
        } catch (error) {
            setError(error instanceof Error ? error.message : String(error));
        } finally {
            saveBtn.disabled = false;
        }
    });
}
