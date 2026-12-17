import { api } from './api.js';
import { drawImage } from './annotationDrawing.js';
import { h, requireId } from './dom.js';
import { projectName, setSelectedAnnotation } from './globals.js';
import type { Annotation, CompareObject, Comparison, PredictionRunOut } from './types.js';
import { enhanceSelect } from './ui/select.js';

/**
 * The Compare tab: every submitted pass of the image over one another, each in
 * its annotator's colour, and below them one row per object -- agreed, a label
 * conflict, or missing from someone's pass. A reviewer keeps or drops each
 * object, or relabels it, and approves the result as the final annotation.
 */

/** One colour per participant, in order; the AI's is always the last one. */
const PALETTE = ['#2563eb', '#f97316', '#16a34a', '#db2777', '#7c3aed', '#0891b2'];
const AI_COLOUR = '#64748b';
const DROP = '';

let withAi = false;
let runId: string | null = null;
let runs: PredictionRunOut[] = [];
let shown: Comparison | null = null;
/** Per object row, the label to keep it under, or DROP. */
let choices: string[] = [];

const percent = (value: number | null): string => (value === null ? '–' : `${Math.round(value * 100)}%`);

function colours(comparison: Comparison): Map<string, string> {
    return new Map(comparison.participants.map((p, i) => [p.key, p.key === 'ai' ? AI_COLOUR : PALETTE[i % PALETTE.length]]));
}

/** Keep an object most participants drew, under the label most of them gave it. */
function defaultChoice(item: CompareObject, participants: number): string {
    const votes = Object.values(item.members).filter((a) => a.label === item.label).length;
    return votes * 2 > participants ? item.label : DROP;
}

function stateBadge(item: CompareObject): HTMLElement {
    const labels = new Set(Object.values(item.members).map((a) => a.label));
    const conflict = item.state === 'conflict' && labels.size === 1 && item.cer != null ? 'Text conflict' : 'Label conflict';
    const text = { agreed: 'Agreed', conflict, missing: 'Missing' }[item.state];
    return h('span', { class: `ma-state ma-state--${item.state}` }, text);
}

function choiceSelect(item: CompareObject, row: number, readOnly: boolean): HTMLElement {
    const labels = [...new Set(Object.values(item.members).map((a) => a.label))];
    const select = h('select', { class: 'vf-select ma-choice', 'data-size': 'sm', 'aria-label': `Object ${row + 1} in the final annotation` },
        h('option', { value: DROP }, 'Drop'),
        ...labels.map((label) => h('option', { value: label }, `Keep as ${label}`)));
    select.value = choices[row];
    select.disabled = readOnly;
    select.addEventListener('change', () => {
        choices[row] = select.value;
        renderSummary();
    });
    const cell = h('span', {}, select);
    enhanceSelect(select);
    return cell;
}

function renderSummary(): void {
    const kept = choices.filter((choice) => choice !== DROP).length;
    const approve = document.getElementById('compare-approve');
    if (approve) approve.textContent = `Approve final (${kept})`;
}

function renderPanel(comparison: Comparison, canReview: boolean, onApprove: () => void, refresh: () => void): void {
    const tint = colours(comparison);
    const names = new Map(comparison.participants.map((p) => [p.key, p.initials ?? p.name]));
    const legend = comparison.participants.map((p) => h('span', { class: 'ma-legend' },
        h('i', { style: `border-color:${tint.get(p.key)}` }), p.name));
    const aiToggle = h('input', { type: 'checkbox', id: 'compare-ai' });
    aiToggle.checked = withAi;
    aiToggle.addEventListener('change', () => {
        withAi = aiToggle.checked;
        if (!withAi) runId = null;
        refresh();
    });
    const runSelect = h('select', { class: 'vf-select', id: 'compare-run', 'data-size': 'sm', 'aria-label': 'Model run' },
        h('option', { value: '' }, 'All predictions'),
        ...runs.map((run) => h('option', { value: run.id },
            `${run.model || run.kind} · ${new Date(run.created_at).toLocaleString()}`)));
    runSelect.value = runId ?? '';
    runSelect.addEventListener('change', () => {
        runId = runSelect.value || null;
        if (runId) withAi = true;
        refresh();
    });
    const runHolder = h('span', { class: 'ma-model__control' }, runSelect);
    enhanceSelect(runSelect);
    const counts = (['agreed', 'conflict', 'missing'] as const)
        .map((state) => `${comparison.objects.filter((o) => o.state === state).length} ${state}`).join(', ');
    const pairs = comparison.pairwise.map((p) => `${names.get(p.a)} ↔ ${names.get(p.b)} ${percent(p.f1)}`).join(' · ');

    const withCer = comparison.objects.some((item) => item.cer !== undefined && item.cer !== null);
    const rows = comparison.objects.map((item, row) => {
        const tr = h('tr', {},
            h('td', {}, String(row + 1)),
            h('td', {}, stateBadge(item)),
            ...comparison.participants.map((p) => {
                const member = item.members[p.key];
                const different = member && member.label !== item.label;
                const shown = member ? (member.text !== undefined && member.text !== null ? member.text : member.label) : null;
                return h('td', { class: different ? 'is-different' : '' },
                    member ? shown : h('span', { class: 'ma-missing' }, 'missing'));
            }),
            h('td', {}, item.iou.toFixed(2)),
            withCer ? h('td', {}, item.cer !== undefined && item.cer !== null ? item.cer.toFixed(2) : '–') : null,
            h('td', {}, choiceSelect(item, row, !canReview)));
        // Pointing at a row picks its first shape out on the canvas.
        tr.addEventListener('mouseenter', () => {
            setSelectedAnnotation(Object.values(item.members)[0]);
            drawImage();
        });
        return tr;
    });

    const tasks = comparison.tasks ?? [];
    const fields = comparison.fields ?? [];
    const weighted = weightedTaskAgreement(comparison.tasks ?? []);
    const namesAll = new Map<string, string>([
        ...comparison.participants.map((p) => [p.key, p.name] as [string, string]),
        ['final', 'Final'], ['ai', 'AI'],
    ]);
    const fieldKeys: string[] = [];
    for (const field of fields) {
        for (const key of Object.keys(field.values)) {
            if (!fieldKeys.includes(key)) fieldKeys.push(key);
        }
    }
    const orderedFieldKeys = [
        ...(fieldKeys.includes('final') ? ['final'] : []),
        ...comparison.participants.map((p) => p.key).filter((key) => fieldKeys.includes(key)),
        ...fieldKeys.filter((key) => key !== 'final' && !comparison.participants.some((p) => p.key === key)),
    ];
    const showValue = (value: unknown): string => {
        if (value === undefined || value === null || value === '') return '–';
        if (Array.isArray(value)) return value.length ? value.join(', ') : '–';
        if (typeof value === 'boolean') return value ? 'yes' : 'no';
        if (typeof value === 'object') return JSON.stringify(value);
        return String(value);
    };
    const taskTable = tasks.length ? h('section', { class: 'ma-compare__extra', 'aria-label': 'Agreement by task' },
        h('h2', { class: 'ma-compare__subhead' }, 'By task'),
        h('div', { class: 'ma-compare__scroll' }, h('table', { class: 'ma-compare__sub ma-cmp-tasks' },
            h('thead', {}, h('tr', {},
                h('th', {}, 'Task'), h('th', {}, 'Metric'), h('th', {}, 'Weight'), h('th', {}, 'Agreement'))),
            h('tbody', {}, ...tasks.map((task) => {
                return h('tr', { 'data-task': task.task },
                    h('td', {}, task.task),
                    h('td', {}, task.metric ?? '–'),
                    h('td', {}, task.weight.toFixed(1)),
                    h('td', {}, h('span', { class: `ma-agree ma-agree--${task.agreement === null ? 'none' : task.agreement >= 0.8 ? 'good' : 'warn'}` },
                        percent(task.agreement))));
            }))))) : null;
    const fieldTable = fields.length ? h('section', { class: 'ma-compare__extra', 'aria-label': 'Agreement by field' },
        h('h2', { class: 'ma-compare__subhead' }, 'By field'),
        h('div', { class: 'ma-compare__scroll' }, h('table', { class: 'ma-compare__sub ma-cmp-fields' },
            h('thead', {}, h('tr', {},
                h('th', {}, 'Field'), h('th', {}, 'Type'), h('th', {}, 'Weight'),
                ...orderedFieldKeys.map((key) => h('th', {}, namesAll.get(key) ?? key)),
                h('th', {}, 'Agreement'))),
            h('tbody', {}, ...fields.map((field) => {
                const shown = orderedFieldKeys.map((key) => showValue(field.values[key]));
                const distinct = new Set(shown);
                return h('tr', { 'data-field': field.field },
                    h('td', {}, field.field),
                    h('td', {}, field.type),
                    h('td', {}, field.weight.toFixed(1)),
                    ...orderedFieldKeys.map((key, at) => h('td', { class: distinct.size > 1 ? 'is-different' : '' },
                        shown[at])),
                    h('td', {}, percent(field.agreement)));
            }))))) : null;
    const panelNodes = [
        h('div', { class: 'ma-compare__bar' },
            h('strong', {}, `Agreement ${percent(comparison.agreement)}`),
            h('span', { class: 'ma-muted' }, `incl. AI ${percent(comparison.agreement_ai)}`),
            weighted !== null ? h('span', { class: 'ma-muted' }, `weighted tasks ${percent(weighted)}`) : null,
            ...legend,
            h('label', { class: 'ma-muted ma-switch' }, h('span', { class: 'vf-switch vf-switch--sm' }, aiToggle, h('span', {})), 'Show AI'),
            runs.length ? h('label', { class: 'ma-model' }, h('span', { class: 'ma-muted' }, 'Model'), runHolder) : null,
            h('span', { class: 'ma-spacer' }),
            canReview ? h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--primary', id: 'compare-approve', onclick: onApprove,
            }) : null),
        h('p', { class: 'ma-muted ma-compare__note' }, `${comparison.objects.length} objects: ${counts}.`,
            pairs ? ` Pairwise F1: ${pairs}.` : ''),
        h('div', { class: 'ma-compare__scroll' }, h('table', { class: 'ma-compare__table' },
            h('thead', {}, h('tr', {}, h('th', {}, '#'), h('th', {}, 'State'),
                ...comparison.participants.map((p) => h('th', {}, h('i', { class: 'ma-dot', style: `background:${tint.get(p.key)}` }), p.name)),
                h('th', {}, 'Min IoU'), withCer ? h('th', {}, 'CER') : null, h('th', {}, 'Final'))),
            h('tbody', {}, ...rows))),
        taskTable,
        fieldTable,
    ].filter((node): node is HTMLElement => node !== null);
    requireId('compare-panel').replaceChildren(...panelNodes);
    renderSummary();
}

/** The weighted mean of the per-task agreements, or null when no task has one. */
function weightedTaskAgreement(tasks: Comparison['tasks']): number | null {
    const scored = tasks.filter((task) => task.agreement !== null && task.weight > 0);
    if (!scored.length) return null;
    const total = scored.reduce((sum, task) => sum + task.weight, 0);
    if (total <= 0) return null;
    return scored.reduce((sum, task) => sum + task.weight * (task.agreement ?? 0), 0) / total;
}

/**
 * Fetch the comparison and lay it out; the shapes it returns go on the canvas.
 * ``approve`` is called with the objects the reviewer kept.
 */
export async function showComparison(
    filename: string, canReview: boolean, approve: (kept: Annotation[]) => void, refresh: () => void,
): Promise<Annotation[]> {
    // ``refresh`` shows the image again, after the AI was shown or hidden.
    if (!runs.length) {
        try {
            runs = await api.runs.list(projectName, { limit: 200 });
        } catch {
            runs = [];
        }
    }
    const comparison = await api.sets.compare(projectName, filename, withAi, runId);
    shown = comparison;
    choices = comparison.objects.map((item) => defaultChoice(item, comparison.participants.length));
    const panel = requireId('compare-panel');
    panel.hidden = false;
    renderPanel(comparison, canReview, () => approve(kept()), refresh);
    const tint = colours(comparison);
    return comparison.objects.flatMap((item) =>
        Object.entries(item.members).map(([key, annotation]) => ({ ...annotation, tint: tint.get(key) })));
}

/** The objects kept, under the labels chosen. */
function kept(): Annotation[] {
    return shown.objects.flatMap((item, row) =>
        choices[row] === DROP ? [] : [{ ...item.merged, label: choices[row] }]);
}

export function hideComparison(): void {
    requireId('compare-panel').hidden = true;
}
