import { api } from './api.js';
import { classPicker, parseClasses } from './classPicker.js';
import { h, plural, query, queryAll, requireId } from './dom.js';
import { createImporter, type ImportMedia } from './importHandler.js';
import { hideLoadingOverlay, showLoadingOverlay } from './spinnerLoader.js';
import type { ClassBalance, ClassBalanceRow, ProjectStatistics } from './types.js';
import { notifyError } from './ui/tray.js';

/** The dashboard: project cards and their import, classes and overview dialogs. */

/** Plotly is loaded as a classic script; only `newPlot` is used. */
declare const Plotly: {
    newPlot(element: HTMLElement, data: object[], layout: object, config?: object): Promise<void>;
};

function openModal(modal: HTMLElement): void {
    modal.style.display = 'flex';
}

function closeModal(modal: HTMLElement): void {
    modal.style.display = 'none';
}

// ------------------------------------------------------------ card actions

function initCardActions(): void {
    const importModal = requireId('import-modal');
    const importForm = requireId<HTMLFormElement>('import-form');
    const importSubmit = query<HTMLButtonElement>('button[type="submit"]', importForm);
    const importer = createImporter(requireId('import-zone'), (ready) => {
        importSubmit.disabled = !ready;
    });
    const classesModal = requireId('classes-modal');
    const classesForm = requireId<HTMLFormElement>('classes-form');
    const classesInput = requireId<HTMLInputElement>('new-class-names');
    const classesSubmit = query<HTMLButtonElement>('button[type="submit"]', classesForm);
    let existing: string[] = [];
    const picker = classPicker(classesInput, requireId('new-class-picker'), () => existing);
    let project = '';
    let imported = false;

    const actions: Record<string, (button: HTMLButtonElement) => void> = {
        overview: () => showOverview(project),
        import: (button) => {
            importer.reset();
            importer.setMedia(button.dataset.media as ImportMedia);
            imported = false;
            importSubmit.textContent = 'Import';
            requireId('import-project-name').textContent = project;
            openModal(importModal);
        },
        classes: async () => {
            requireId('classes-project-name').textContent = project;
            existing = [];
            picker.reset();
            classesSubmit.disabled = true;
            openModal(classesModal);
            const note = requireId('existing-classes');
            try {
                const classes = await api.projects.classes(project);
                existing = classes.map((name) => name.toLowerCase());
                note.textContent = `Already in the project: ${classes.join(', ')}. New classes are numbered after them.`;
            } catch (error) {
                note.textContent = `Could not load the existing classes: ${error.message}`;
            }
            picker.render();
        },
    };

    queryAll('.project-card').forEach((card) => {
        const menu = query('.menu-dropdown', card);
        query('.menu-btn', card).addEventListener('click', (event) => {
            event.stopPropagation();
            const opening = menu.hidden;
            queryAll('.menu-dropdown').forEach((m) => { m.hidden = true; });
            menu.hidden = !opening;
        });
        queryAll<HTMLButtonElement>('[data-action]', menu).forEach((button) => {
            button.addEventListener('click', (event) => {
                event.stopPropagation();
                menu.hidden = true;
                project = card.dataset.project;
                actions[button.dataset.action](button);
            });
        });
        card.addEventListener('click', (event) => {
            // Links on the card (its settings) go where they point.
            if (event.target instanceof Element && event.target.closest('a')) return;
            const url = `/annotation/${encodeURIComponent(card.dataset.project)}`;
            // Modifier-click opens a new tab, as on any link.
            if (event.ctrlKey || event.metaKey || event.shiftKey) {
                window.open(url, '_blank');
                return;
            }
            showLoadingOverlay(`Opening ${card.dataset.project}…`);
            window.location.href = url;
        });
    });
    document.addEventListener('click', () => queryAll('.menu-dropdown').forEach((m) => { m.hidden = true; }));

    query('.close-btn', importModal).addEventListener('click', () => {
        closeModal(importModal);
        importer.reset();
    });
    importForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (imported) {
            location.reload();
            return;
        }
        if (!importer.uploadId) return;
        importSubmit.disabled = true;
        importSubmit.textContent = 'Importing…';
        try {
            const result = await api.projects.importUpload(project, { upload_id: importer.uploadId });
            if (!result.rejected.length) {
                location.reload();
                return;
            }
            const videos = result.new_videos > 0;
            importer.showResult(videos ? result.new_videos : result.new_images, videos ? 'video' : 'image',
                                result.rejected);
            imported = true;
            importSubmit.textContent = 'Done';
        } catch (error) {
            notifyError('Import failed', error);
            importSubmit.textContent = 'Import';
        } finally {
            importSubmit.disabled = false;
        }
    });

    query('.close-btn', classesModal).addEventListener('click', () => closeModal(classesModal));
    classesInput.addEventListener('input', () => {
        classesSubmit.disabled = !parseClasses(classesInput.value).some((c) => !existing.includes(c.toLowerCase()));
    });
    classesForm.addEventListener('submit', async (event) => {
        event.preventDefault();
        const fresh = parseClasses(classesInput.value).filter((c) => !existing.includes(c.toLowerCase()));
        if (!fresh.length) return;
        classesSubmit.disabled = true;
        try {
            await api.projects.addClasses(project, fresh);
            closeModal(classesModal);
        } catch (error) {
            notifyError('Could not add the classes', error);
            classesSubmit.disabled = false;
        }
    });

    const overviewModal = requireId('overview-modal');
    query('.close-btn', overviewModal).addEventListener('click', () => closeModal(overviewModal));
}

// --------------------------------------------------------------- overview

const CHART_LAYOUT = {
    margin: { t: 40, r: 16, b: 40, l: 48 },
    font: { family: 'Inter, sans-serif', size: 12 },
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
};

function chart(id: string, empty: string, data: object[] | null, title: string): void {
    const element = requireId(id);
    element.replaceChildren();
    if (!data) {
        element.innerHTML = `<p class="vf-hint">${empty}</p>`;
        return;
    }
    void Plotly.newPlot(element, data, { ...CHART_LAYOUT, title: { text: title } },
                        { displayModeBar: false, responsive: true });
}

async function showOverview(project: string): Promise<void> {
    requireId('overview-project-name').textContent = project;
    requireId('overview-total').textContent = 'Loading…';
    requireId('class-balance').replaceChildren();
    openModal(requireId('overview-modal'));
    let stats: ProjectStatistics;
    let balance: ClassBalance;
    try {
        [stats, balance] = await Promise.all([api.projects.statistics(project), api.projects.classBalance(project)]);
    } catch (error) {
        requireId('overview-total').textContent = `Could not load the statistics: ${error.message}`;
        return;
    }
    requireId('overview-total').textContent =
        `${stats.total_images} images · ${stats.annotated_images} annotated · ${stats.reviewed_images} reviewed`;
    chart('image-stats', 'No images yet.', stats.total_images ? [{
        type: 'pie', hole: 0.55, sort: false,
        values: [stats.annotated_images, stats.non_annotated_images],
        labels: ['Annotated', 'Not annotated'],
        marker: { colors: ['#16a34a', '#e2e8f0'] },
    }] : null, 'Progress');
    chart('annotations-per-image', 'No annotations yet.', stats.annotations_per_image.some((count) => count > 0) ? [{
        type: 'histogram', x: stats.annotations_per_image, marker: { color: '#64748b' },
    }] : null, 'Annotations per image');
    renderBalance(balance);
}

/** The class balance: one row per class with a bar for its share, then what to do about it. */
function renderBalance(balance: ClassBalance): void {
    const video = balance.unit === 'frame';
    const largest = Math.max(1, ...balance.classes.map((row) => row.instances));
    const sizes = (row: ClassBalanceRow) => row.sizes ? `${row.sizes.small} / ${row.sizes.medium} / ${row.sizes.large}` : '–';
    const head = ['Class', 'Annotations', video ? 'Frames' : 'Images', 'Share', 'Small / medium / large',
                  ...(video ? ['Tracks'] : []), 'To review'];
    const rows = balance.classes.map((row) => h('tr', { class: row.under_represented ? 'is-short' : '' },
        h('th', { scope: 'row' }, row.label, row.under_represented
            ? h('span', { class: 'balance-flag', 'data-tip': 'Under-represented' }, 'short') : null),
        h('td', {}, h('span', { class: 'balance-bar' },
            h('span', { style: `width: ${(100 * row.instances) / largest}%` })), String(row.instances)),
        h('td', {}, String(row.images)),
        h('td', {}, `${Math.round(row.share * 100)}%`),
        h('td', {}, sizes(row)),
        video ? h('td', {}, String(row.tracks ?? 0)) : null,
        h('td', {}, row.predictions ? String(row.predictions) : '–')));
    const ratio = balance.imbalance_ratio === null ? '' : ` · imbalance ${balance.imbalance_ratio}:1`;
    requireId('class-balance').replaceChildren(
        h('h3', {}, 'Class balance'),
        h('p', { class: 'vf-hint' },
            `${balance.labelled_images} of ${plural(balance.total_images, balance.unit)} labelled · `
            + `${balance.objects_per_image} per labelled ${balance.unit} (up to ${balance.max_objects_per_image})${ratio}`),
        balance.classes.length
            ? h('table', { class: 'balance-table' },
                h('thead', {}, h('tr', {}, ...head.map((text) => h('th', { scope: 'col' }, text)))),
                h('tbody', {}, ...rows))
            : h('p', { class: 'vf-hint' }, 'No classes yet.'),
        balance.suggestions.length
            ? h('ul', { class: 'balance-suggestions' }, ...balance.suggestions.map((text) => h('li', {}, text)))
            : null,
    );
}

initCardActions();
hideLoadingOverlay();
