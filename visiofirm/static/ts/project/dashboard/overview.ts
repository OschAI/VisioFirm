/** The Overview dialog of a project's card: how far it is, and how its classes are balanced. */
import { api } from '../../core/api.js';
import { errorText, h, plural, requireId } from '../../core/dom.js';
import { colourNamed } from '../../core/theme.js';
import { latest } from '../../core/latest.js';
import { loadPart } from '../../core/loadPart.js';
import type { ClassBalance, ClassBalanceRow, ProjectStatistics } from '../../core/types.js';
import { initModal } from '../../ui/modal.js';
import { notifyError } from '../../ui/tray.js';
import type { Trace } from '../charts.js';

const modal = initModal(requireId('overview-modal'));

/** The overview in view: an answer for one opened before is not shown. */
const overviews = latest();

async function chart(id: string, empty: string, data: Trace[] | null, title: string): Promise<void> {
    const isLatest = overviews.watch();
    const element = requireId(id);
    element.replaceChildren();
    if (!data) {
        element.innerHTML = `<p class="vf-hint">${empty}</p>`;
        return;
    }
    element.innerHTML = '<p class="vf-hint">Loading…</p>';
    try {
        const { draw } = await loadPart(() => import('../charts.js'));
        if (!isLatest()) return;
        element.replaceChildren();
        await draw(element, data, title);
    } catch (error) {
        if (!isLatest()) return;
        element.innerHTML = '<p class="vf-hint">The chart did not load.</p>';
        notifyError(`Could not draw the chart "${title}"`, error, { retry: () => { if (isLatest()) void chart(id, empty, data, title); } });
    }
}

export async function showOverview(project: string, title: string): Promise<void> {
    const isLatest = overviews.begin();
    requireId('overview-project-name').textContent = title;
    requireId('overview-total').textContent = 'Loading…';
    requireId('class-balance').replaceChildren();
    modal.open();
    let stats: ProjectStatistics;
    let balance: ClassBalance;
    try {
        [stats, balance] = await Promise.all([api.projects.statistics(project), api.projects.classBalance(project)]);
        if (!isLatest()) return;
    } catch (error) {
        if (!isLatest()) return;
        requireId('overview-total').textContent = `Could not load the statistics: ${errorText(error)}`;
        return;
    }
    requireId('overview-total').textContent =
        `${stats.total_images} images · ${stats.annotated_images} annotated · ${stats.reviewed_images} reviewed`;
    void chart('image-stats', 'No images yet.', stats.total_images ? [{
        type: 'pie', hole: 0.55, sort: false,
        values: [stats.annotated_images, stats.non_annotated_images],
        labels: ['Annotated', 'Not annotated'],
        marker: { colors: ['#16a34a', colourNamed('--vf-line')] },
    }] : null, 'Progress');
    void chart('annotations-per-image', 'No annotations yet.', stats.annotations_per_image.some((count) => count > 0) ? [{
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
                  ...(video ? ['Tracks'] : []), 'Suggestions'];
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
            `${balance.labelled_images} of ${plural(balance.total_images, balance.unit)} annotated · `
            + `${balance.objects_per_image} per annotated ${balance.unit} (up to ${balance.max_objects_per_image})${ratio}`),
        balance.classes.length
            ? h('table', { class: 'balance-table' },
                h('thead', {}, h('tr', {}, ...head.map((text) => h('th', { scope: 'col' }, text)))),
                h('tbody', {}, ...rows))
            : h('p', { class: 'vf-hint' }, 'No classes yet.'),
        ...(balance.suggestions.length
            ? [h('ul', { class: 'balance-suggestions' }, ...balance.suggestions.map((text) => h('li', {}, text)))]
            : []),
    );
}
