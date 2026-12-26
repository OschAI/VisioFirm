/** An action that waits for Approve or Reject: with its dry run's preview, or with what it was called with. */
import { h, plural, queryAll } from '../core/dom.js';
import type { Approval, Preview } from './api.js';
import { view } from './view.js';

/** The headline of a preview, or null when it is not one of the kinds told in words. */
function headline(d: Preview): string | null {
    const annotations = (n: number) => plural(n, 'annotation');
    if (d.would_delete_images != null) {
        const held = Object.values(d.by_class ?? {}).reduce((sum, n) => sum + n, 0);
        const what = `${plural(d.would_delete_images, 'image')}${held ? ` and their ${annotations(held)}` : ''}`;
        return d.project ? `Would delete the project “${d.project}”: ${what}` : `Would delete ${what}`;
    }
    if (d.would_remove_class != null) {
        return `Would remove the class “${d.would_remove_class}”`
            + (d.would_delete ? ` and delete its ${annotations(d.would_delete)}` : '');
    }
    if (d.frame != null && d.with != null) {
        const labels = d.with.length ? ` (${d.with.map(a => a.label).join(', ')})` : '';
        const replaced = d.would_replace?.length ?? 0;
        return `Would set frame ${d.frame} to ${annotations(d.with.length)}${labels}`
            + (replaced ? `, replacing ${annotations(replaced)}` : '');
    }
    if (d.would_delete_tag != null) return `Would delete the tag “${d.would_delete_tag.name}”`;
    if (d.would_delete != null) return `Would delete ${annotations(d.would_delete)}`;
    if (d.would_accept != null) return `Would accept ${annotations(d.would_accept)}`;
    if (d.would_relabel != null) return `Would relabel ${annotations(d.would_relabel)} as ${d.to}`;
    return null;
}

/**
 * A destructive tool's dry run, in words: what would change, per class, and
 * where. Null when the preview is not one of the counted kinds, so the raw
 * text is shown instead.
 */
function describePreview(d: Preview | null | undefined): HTMLElement | null {
    const title = d ? headline(d) : null;
    if (!d || title === null) return null;
    const images = Array.isArray(d.images) ? d.images : [];
    const classes = Object.entries(d.by_class ?? {});
    const shown = images.slice(0, 4).join(', ') + (images.length > 4 ? `, +${images.length - 4} more` : '');
    return h('div', { class: 'vf-approval-preview' },
        h('div', {}, h('strong', {}, title),
            images.length && d.would_delete_images == null ? ` on ${plural(images.length, 'image')}` : ''),
        classes.length ? h('div', { class: 'vf-approval-classes' },
            ...classes.map(([name, n]) => h('span', { class: 'vf-approval-class' }, `${name} ${n}`))) : null,
        images.length ? h('div', { class: 'vf-approval-images' }, shown) : null,
        d.blocked ? h('div', { class: 'vf-approval-blocked' }, `Refused as asked: ${d.blocked}`) : null);
}

const WHY = 'VisioFirm asks before deleting or replacing, and before changing settings, classes or fields. '
    + 'Your workspace can let a tool run without this question.';
const RULE = 'A rule of your workspace has a person agree before an agent uses this tool.';

const setDisabled = (box: HTMLElement, disabled: boolean): void =>
    queryAll<HTMLButtonElement>('button', box).forEach((button) => { button.disabled = disabled; });

/** Ask about an action; `decide` sends the answer, and is false when that failed. */
export function askApproval(asked: Approval, decide: (approve: boolean) => Promise<boolean>): HTMLElement {
    const answer = async (approve: boolean): Promise<void> => {
        setDisabled(box, true);
        if (await decide(approve)) box.classList.add(approve ? 'approved' : 'rejected');
        else setDisabled(box, false);
    };
    const box = h('div', { class: 'vf-approval' },
        h('div', {}, h('strong', {}, 'Approve '), h('code', {}, asked.name), '?'),
        describePreview(asked.preview_data) ?? (asked.preview ? h('div', { class: 'vf-approval-preview' }, asked.preview) : null),
        h('div', { class: 'vf-approval-why' }, asked.by_rule ? RULE : WHY),
        h('details', { open: !asked.preview }, h('summary', {}, 'Arguments'), h('pre', {}, JSON.stringify(asked.arguments, null, 2))),
        h('div', { class: 'vf-approval-actions' },
            h('button', { class: 'vf-btn vf-btn--danger-solid', type: 'button', onclick: () => void answer(true) }, 'Approve'),
            h('button', { class: 'vf-btn', type: 'button', onclick: () => void answer(false) }, 'Reject')));
    return box;
}

/** The last one asked about was answered, here or in another window. */
export function approvalAnswered(how: 'approved' | 'rejected'): void {
    const pending = queryAll('.vf-approval:not(.approved):not(.rejected)', view.log).at(-1);
    if (!pending) return;
    pending.classList.add(how);
    setDisabled(pending, true);
}
