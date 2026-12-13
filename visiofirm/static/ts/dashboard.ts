import { api } from './api.js';
import { h, plural, query, queryAll, requireId } from './dom.js';
import { createImporter, type ImportMedia } from './importHandler.js';
import { hideLoadingOverlay, showLoadingOverlay } from './spinnerLoader.js';
import type { AnnotationFileSummary, ClassBalance, ClassBalanceRow, ProjectStatistics, SetupType } from './types.js';

/** The dashboard: project cards and the create, import, classes, overview and delete dialogs. */

/** Plotly is loaded as a classic script; only `newPlot` is used. */
declare const Plotly: {
    newPlot(element: HTMLElement, data: object[], layout: object, config?: object): Promise<void>;
};

const COCO_CLASSES = [
    'person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat',
    'traffic light', 'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog', 'horse',
    'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella', 'handbag', 'tie',
    'suitcase', 'frisbee', 'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat', 'baseball glove',
    'skateboard', 'surfboard', 'tennis racket', 'bottle', 'wine glass', 'cup', 'fork', 'knife', 'spoon',
    'bowl', 'banana', 'apple', 'sandwich', 'orange', 'broccoli', 'carrot', 'hot dog', 'pizza', 'donut',
    'cake', 'chair', 'couch', 'potted plant', 'bed', 'dining table', 'toilet', 'tv', 'laptop', 'mouse',
    'remote', 'keyboard', 'cell phone', 'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book',
    'clock', 'vase', 'scissors', 'teddy bear', 'hair drier', 'toothbrush',
];

const STEPS = ['details', 'type', 'data', 'review'] as const;
type Step = typeof STEPS[number];

/** Classes typed into a field: commas, semicolons or dots separate them. */
function parseClasses(text: string): string[] {
    return text.split(/[,;.]/).map((name) => name.trim()).filter(Boolean);
}

function openModal(modal: HTMLElement): void {
    modal.style.display = 'flex';
}

function closeModal(modal: HTMLElement): void {
    modal.style.display = 'none';
}

/**
 * The COCO class picker under a classes field: click to toggle, filter,
 * select every class shown, or clear. The field stays the source of truth.
 */
function classPicker(input: HTMLInputElement, picker: HTMLElement, excluded: () => string[] = () => []) {
    const search = query<HTMLInputElement>('.class-search', picker);
    const tags = query('.class-tags', picker);
    const selected = () => new Set(parseClasses(input.value).map((name) => name.toLowerCase()));
    const shown = () => {
        const filter = search.value.trim().toLowerCase();
        const skip = new Set(excluded());
        return COCO_CLASSES.filter((name) => name.includes(filter) && !skip.has(name));
    };
    const write = (names: string[]) => {
        input.value = names.join(', ');
        input.dispatchEvent(new Event('input', { bubbles: true }));
    };

    function render(): void {
        const chosen = selected();
        tags.replaceChildren(...shown().map((name) => {
            const tag = document.createElement('button');
            tag.type = 'button';
            tag.className = 'class-suggestion';
            tag.classList.toggle('selected', chosen.has(name));
            tag.setAttribute('aria-pressed', String(chosen.has(name)));
            tag.textContent = name;
            tag.addEventListener('click', () => {
                const current = parseClasses(input.value);
                const kept = current.filter((c) => c.toLowerCase() !== name);
                write(kept.length === current.length ? [...current, name] : kept);
            });
            return tag;
        }));
    }

    search.addEventListener('input', render);
    input.addEventListener('input', render);
    query('[data-select-all]', picker).addEventListener('click', () => {
        const chosen = selected();
        write([...parseClasses(input.value), ...shown().filter((name) => !chosen.has(name))]);
    });
    query('[data-clear]', picker).addEventListener('click', () => write([]));
    return {
        render,
        reset(): void {
            search.value = '';
            input.value = '';
            render();
        },
    };
}

// ----------------------------------------------------------------- create

function initCreateDialog(): void {
    const modal = requireId('create-modal');
    const form = requireId<HTMLFormElement>('project-form');
    const nameInput = requireId<HTMLInputElement>('project-name');
    const classesInput = requireId<HTMLInputElement>('class-names');
    const orgSelect = requireId<HTMLSelectElement>('project-org');
    const fps = requireId<HTMLInputElement>('target-fps');
    const backBtn = query<HTMLButtonElement>('[data-back]', form);
    const nextBtn = query<HTMLButtonElement>('[data-next]', form);
    const createBtn = query<HTMLButtonElement>('[data-create]', form);
    const picker = classPicker(classesInput, requireId('class-picker'));
    let uploadReady = false;
    let setupType: SetupType | null = null;
    let step: Step = 'details';

    const importer = createImporter(requireId('create-zone'), (ready) => {
        uploadReady = ready;
        refresh();
    });

    /** Why the user cannot leave a step yet, or null when they can. */
    function blocker(at: Step): string | null {
        if (at === 'details') {
            if (!nameInput.value.trim()) return 'Name the project.';
            if (!parseClasses(classesInput.value).length) return 'Add at least one class.';
        }
        if (at === 'type' && !setupType) return 'Choose an annotation type.';
        if (at === 'data' && !uploadReady) return 'Add some data and wait for the upload to finish.';
        return null;
    }

    function reachable(target: Step): boolean {
        return STEPS.slice(0, STEPS.indexOf(target)).every((s) => blocker(s) === null);
    }

    function refresh(): void {
        const index = STEPS.indexOf(step);
        queryAll<HTMLButtonElement>('.tab-btn', form).forEach((tab) => {
            const target = tab.dataset.step as Step;
            tab.classList.toggle('active', target === step);
            tab.classList.toggle('disabled', !reachable(target));
        });
        queryAll('.tab-content', form).forEach((panel) => {
            panel.classList.toggle('active', panel.dataset.panel === step);
        });
        backBtn.hidden = index === 0;
        nextBtn.hidden = step === 'review';
        createBtn.hidden = step !== 'review';
        const reason = blocker(step);
        nextBtn.disabled = reason !== null;
        nextBtn.title = reason ?? '';
    }

    async function show(target: Step): Promise<void> {
        if (!reachable(target)) return;
        if (target === 'review') await renderReview();
        step = target;
        refresh();
    }

    async function renderReview(): Promise<void> {
        const review = requireId('review');
        const rows: Array<[string, string]> = [
            ['Name', nameInput.value.trim()],
            ['Type', setupType ?? ''],
            ['Classes', parseClasses(classesInput.value).join(', ')],
        ];
        review.replaceChildren(...rows.flatMap(([term, value]) => {
            const dt = document.createElement('dt');
            dt.textContent = term;
            const dd = document.createElement('dd');
            dd.textContent = value;
            return [dt, dd];
        }));
        const summary = requireId('annotation-summary');
        summary.replaceChildren();
        if (setupType === 'Classification' || !importer.uploadId) return;
        try {
            renderAnnotationSummary(summary, await api.uploads.inspectAnnotations(
                importer.uploadId, parseClasses(classesInput.value).join(','),
            ));
        } catch (error) {
            summary.textContent = `Could not read the annotation files: ${error.message}`;
        }
    }

    async function open(): Promise<void> {
        form.reset();
        picker.reset();
        importer.reset();
        setupType = null;
        step = 'details';
        queryAll('.setup-btn', form).forEach((b) => b.classList.remove('selected'));
        requireId('fps-option').hidden = true;
        importer.setMedia('images');
        refresh();
        openModal(modal);
        nameInput.focus();
        // A free name to start from; without one the field stays empty to type in.
        nameInput.value = await api.projects.suggestName().then(found => found.name, () => '');
        if (!orgSelect.options.length) {
            try {
                const orgs = await api.orgs.list();
                orgSelect.replaceChildren(...orgs.map((o) => new Option(o.personal ? 'My workspace' : o.name, o.slug)));
                requireId('project-org-group').hidden = orgs.length < 2;
            } catch (error) {
                console.error('Could not load workspaces:', error.message);
            }
        }
        refresh();
    }

    requireId('new-project-btn').addEventListener('click', open);
    query('.close-btn', modal).addEventListener('click', () => {
        closeModal(modal);
        importer.reset();
    });
    form.addEventListener('input', refresh);
    queryAll<HTMLButtonElement>('.tab-btn', form).forEach((tab) => {
        tab.addEventListener('click', () => show(tab.dataset.step as Step));
    });
    backBtn.addEventListener('click', () => show(STEPS[STEPS.indexOf(step) - 1]));
    nextBtn.addEventListener('click', () => show(STEPS[STEPS.indexOf(step) + 1]));
    queryAll<HTMLButtonElement>('.setup-btn', form).forEach((button) => {
        button.addEventListener('click', () => {
            const changedMedia = (setupType?.includes('Video') ?? false) !== button.dataset.type.includes('Video');
            queryAll('.setup-btn', form).forEach((b) => b.classList.toggle('selected', b === button));
            setupType = button.dataset.type as SetupType;
            const media: ImportMedia = setupType.includes('Video') ? 'videos' : 'images';
            // Files already uploaded are of the other kind; start the data step afresh.
            if (changedMedia && importer.uploadId) importer.reset();
            importer.setMedia(media);
            requireId('fps-option').hidden = media !== 'videos';
            refresh();
        });
    });
    fps.addEventListener('input', () => {
        requireId('fps-value').textContent = fps.value;
    });

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (!importer.uploadId || !setupType) return;
        createBtn.disabled = true;
        showLoadingOverlay('Creating project…');
        try {
            const project = await api.projects.create({
                name: nameInput.value.trim(),
                description: requireId<HTMLTextAreaElement>('description').value,
                setup_type: setupType,
                classes: parseClasses(classesInput.value),
                upload_id: importer.uploadId,
                org: orgSelect.value || null,
                target_fps: Number(fps.value),
            });
            if (project.rejected.length) {
                alert(`${project.name} was created. ${project.rejected.length} file(s) were skipped:\n`
                      + project.rejected.slice(0, 20).map((r) => `${r.filename}: ${r.reason}`).join('\n'));
            }
            location.reload();
        } catch (error) {
            hideLoadingOverlay();
            alert(`Could not create the project: ${error.message}`);
            createBtn.disabled = false;
        }
    });
}

function renderAnnotationSummary(container: HTMLElement, summary: AnnotationFileSummary): void {
    const files = [...summary.coco_files, ...summary.yolo_files];
    if (!files.length) {
        container.innerHTML = '<p class="vf-hint">No annotation files in the upload: images will start unlabelled.</p>';
        return;
    }
    const heading = document.createElement('p');
    heading.textContent = `${summary.annotated_images} annotated image(s) found in ${files.join(', ')}.`;
    const list = document.createElement('ul');
    list.className = 'class-mapping';
    for (const [source, target] of Object.entries(summary.class_mapping)) {
        const item = document.createElement('li');
        item.className = target ? 'match' : 'no-match';
        item.textContent = target ? `${source} → ${target}` : `${source}: no matching class, skipped`;
        list.append(item);
    }
    container.replaceChildren(heading, list);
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
            alert(`Import failed: ${error.message}`);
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
            alert(`Could not add the classes: ${error.message}`);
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
            ? h('span', { class: 'balance-flag', title: 'Under-represented' }, 'short') : null),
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

initCreateDialog();
initCardActions();
hideLoadingOverlay();
