import { api } from '../core/api.js';
import { fieldTable, percent, taskTable, weightedTaskAgreement } from './compareTables.js';
import { h, plural, requireId } from '../core/dom.js';
import { projectName } from './state/page.js';
import { select } from './state/selection.js';
import type { Annotation, CompareObject, Comparison, JsonValue, PredictionRunOut } from '../core/types.js';
import { failedLine, loadingLine } from '../ui/listState.js';
import { enhanceSelect } from '../ui/select.js';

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
/** From this overlap on, shapes lie on one another: only the last drawn would be seen. */
const COVERS = 0.95;

let withAi = false;
let runId: string | null = null;
let runs: PredictionRunOut[] = [];
let runsFailed = false;
/** Per object row, the label to keep it under, or DROP. */
let choices: string[] = [];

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
    const conflict = item.state === 'conflict' && labels.size === 1 && item.cer != null ? 'Text conflict' : 'Class conflict';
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

/** The switch that shows the models' predictions beside the passes. */
function aiSwitch(refresh: () => void): HTMLInputElement {
    const aiToggle = h('input', { type: 'checkbox', id: 'compare-ai' });
    aiToggle.checked = withAi;
    aiToggle.addEventListener('change', () => {
        withAi = aiToggle.checked;
        if (!withAi) runId = null;
        refresh();
    });
    return aiToggle;
}

/** The model run whose predictions are compared. */
function runPicker(refresh: () => void): HTMLElement {
    const runSelect = h('select', { class: 'vf-select', id: 'compare-run', 'data-size': 'sm', 'aria-label': 'Model run' },
        h('option', { value: '' }, 'All suggestions'),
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
    return runHolder;
}

/** One object of the image: its state, what each pass says of it, and what becomes of it. */
function objectRow(comparison: Comparison, item: CompareObject, row: number, canReview: boolean, withCer: boolean): HTMLElement {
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
        select(Object.values(item.members)[0]);
    });
    return tr;
}

function renderPanel(comparison: Comparison, canReview: boolean, onApprove: () => void, refresh: () => void): void {
    const tint = colours(comparison);
    const names = new Map(comparison.participants.map((p) => [p.key, p.initials ?? p.name]));
    const legend = comparison.participants.map((p) => h('span', { class: 'ma-legend' },
        h('i', { style: `border-color:${tint.get(p.key)}` }), p.name));
    const aiToggle = aiSwitch(refresh);
    const runHolder = runPicker(refresh);
    const counts = (['agreed', 'conflict', 'missing'] as const)
        .map((state) => `${comparison.objects.filter((o) => o.state === state).length} ${state}`).join(', ');
    const pairs = comparison.pairwise.map((p) => `${names.get(p.a)} ↔ ${names.get(p.b)} ${percent(p.f1)}`).join(' · ');

    const withCer = comparison.objects.some((item) => item.cer !== undefined && item.cer !== null);
    const rows = comparison.objects.map((item, row) => objectRow(comparison, item, row, canReview, withCer));
    // Of one task alone they would say again what the bar says.
    const tasks = (comparison.tasks ?? []).length > 1 ? comparison.tasks ?? [] : [];
    const weighted = weightedTaskAgreement(tasks);
    const panelNodes = [
        h('div', { class: 'ma-compare__bar' },
            h('strong', {}, `Agreement ${percent(comparison.agreement)}`),
            h('span', { class: 'ma-muted' }, `incl. AI ${percent(comparison.agreement_ai)}`),
            weighted !== null ? h('span', { class: 'ma-muted' }, `weighted tasks ${percent(weighted)}`) : null,
            ...legend,
            h('label', { class: 'ma-muted ma-switch' }, h('span', { class: 'vf-switch vf-switch--sm' }, aiToggle, h('span', {})), 'Show AI'),
            runs.length ? h('label', { class: 'ma-model' }, h('span', { class: 'ma-muted' }, 'Model'), runHolder) : null,
            runsFailed ? failedLine('the model runs', refresh) : null,
            h('span', { class: 'ma-spacer' }),
            canReview ? h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--primary', id: 'compare-approve', onclick: onApprove,
            }) : null),
        h('p', { class: 'ma-muted ma-compare__note' }, comparison.objects.length
            ? `${plural(comparison.objects.length, 'object')}: ${counts}.` : 'Nothing is annotated in these passes.',
            pairs ? ` Pairwise F1: ${pairs}.` : ''),
        h('div', { class: 'ma-compare__scroll' }, h('table', { class: 'ma-compare__table' },
            h('thead', {}, h('tr', {}, h('th', {}, '#'), h('th', {}, 'State'),
                ...comparison.participants.map((p) => h('th', {}, h('i', { class: 'ma-dot', style: `background:${tint.get(p.key)}` }), p.name)),
                h('th', {}, 'Min IoU'), withCer ? h('th', {}, 'CER') : null, h('th', {}, 'Final'))),
            h('tbody', {}, ...rows))),
        taskTable(tasks),
        fieldTable(comparison),
    ].filter((node): node is HTMLElement => node !== null);
    requireId('compare-panel').replaceChildren(...panelNodes);
    renderSummary();
}

/** Say that the comparison loads, in the place of the last one's figures; returns what puts the panel back when none comes. */
function sayLoading(): () => void {
    const panel = requireId('compare-panel');
    const line = loadingLine('the comparison');
    if (panel.hidden) {
        panel.replaceChildren(line);
        panel.hidden = false;
        return () => { if (line.isConnected) hideComparison(); };
    }
    const note = panel.querySelector('.ma-compare__note');
    note?.replaceWith(line);
    return () => { if (note) line.replaceWith(note); };
}

/**
 * Fetch the comparison and lay it out; the shapes it returns go on the canvas.
 * ``approve`` is called with the objects the reviewer kept, and what most passes answered in the fields.
 */
export async function showComparison(
    filename: string, canReview: boolean, approve: (kept: Annotation[], fields: Record<string, JsonValue>) => void, refresh: () => void,
): Promise<{ shapes: Annotation[]; show: () => void }> {
    // ``refresh`` shows the image again, after the AI was shown or hidden.
    const putBack = sayLoading();
    if (!runs.length) {
        const found = await api.runs.list(projectName, { limit: 200 }).catch(() => null);
        runsFailed = found === null;
        runs = found ?? [];
    }
    const comparison = await api.sets.compare(projectName, filename, withAi, runId).catch((error: unknown) => {
        putBack();
        throw error;
    });
    const show = (): void => {
        choices = comparison.objects.map((item) => defaultChoice(item, comparison.participants.length));
        requireId('compare-panel').hidden = false;
        renderPanel(comparison, canReview, () => approve(kept(comparison), agreedFields(comparison)), refresh);
    };
    const tint = colours(comparison);
    const shapes = comparison.objects.flatMap(({ members, iou }) =>
        Object.entries(members).map(([key, annotation], at, { length }) => ({
            ...annotation, tint: tint.get(key), stripe: length > 1 && iou >= COVERS ? { at, of: length } : undefined,
        })));
    return { shapes, show };
}

/** The objects kept, under the labels chosen. */
function kept(comparison: Comparison): Annotation[] {
    return comparison.objects.flatMap((item, row) =>
        choices[row] === DROP ? [] : [{ ...item.merged, label: choices[row] }]);
}

/** What most passes answered, by field. */
const agreedFields = (comparison: Comparison): Record<string, JsonValue> =>
    Object.fromEntries(comparison.fields.filter((field) => field.merged !== null).map((field) => [field.field, field.merged]));

export function hideComparison(): void {
    requireId('compare-panel').hidden = true;
}
