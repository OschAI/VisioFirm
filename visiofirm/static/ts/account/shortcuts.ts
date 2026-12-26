/**
 * Settings > Keyboard shortcuts: every action of the editors with the keys
 * that run it for you, and a way to change each. The server has the list and
 * the rules, so a refusal is its own message; a key another action has can be
 * taken from it on the spot.
 */
import { changeShortcuts, onShortcutsChange, resetShortcuts, shortcuts, type Action } from '../ui/keyboard/actions.js';
import { errorText, h, plural, requireId } from '../core/dom.js';
import { ApiError } from '../core/errorReporter.js';
import { keyLabel } from '../core/keys.js';
import { vfConfirm } from '../ui/dialog.js';
import { keyCaps } from '../ui/keyboard/keyCaps.js';
import { recordKey } from '../ui/keyboard/keyRecorder.js';
import { notifyError } from '../ui/tray.js';

const list = requireId('shortcuts-list');
const search = requireId<HTMLInputElement>('shortcuts-search');
const reset = requireId<HTMLButtonElement>('shortcuts-reset');
const status = requireId('shortcuts-status');

const EDITOR = { image: 'Images', video: 'Video' } as const;
/** The projects named under an action; the rest are counted. */
const MAX_WARNINGS = 3;
const isCustom = (action: Action): boolean => action.id in shortcuts.custom;

/** The actions a refusal says already have the key. */
function conflictsOf(error: unknown): Action[] {
    const ids = error instanceof ApiError && Array.isArray(error.context.conflicts) ? error.context.conflicts : [];
    return shortcuts.actions.filter((action) => ids.includes(action.id));
}

/** Save a change and say so beside the title. */
async function save(changes: Record<string, string[] | null>): Promise<void> {
    await changeShortcuts(changes);
    status.textContent = 'Saved';
}

async function change(action: Action): Promise<void> {
    await recordKey({
        title: action.label,
        body: `Press the key, alone or with ${keyLabel('ctrl')}, Alt or Shift. Digits stay for classes and fields.`,
        current: action.keys[0] ?? null,
        save: (combo) => save({ [action.id]: combo ? [combo] : [] }),
        settle: (error, combo) => {
            const others = conflictsOf(error);
            if (!others.length) return null;
            // They keep their other keys.
            const without = others.map((other) => [other.id, other.keys.filter((key) => key !== combo)]);
            return {
                label: `Use it here, and take it from ${others.map((other) => `\u201c${other.label}\u201d`).join(' and ')}`,
                run: () => save({ ...Object.fromEntries(without), [action.id]: [combo] }),
            };
        },
    });
    focusOn(action.id);
}

function focusOn(id: string): void {
    list.querySelector<HTMLElement>(`[data-shortcut="${id}"] .vf-shortcut__change`)?.focus();
}

async function restore(action: Action): Promise<void> {
    try {
        await save({ [action.id]: null });
    } catch (error) {
        const others = conflictsOf(error).map((other) => `\u201c${other.label}\u201d`).join(' and ');
        notifyError(`\u201c${action.label}\u201d cannot go back to ${action.default_keys.map(keyLabel).join(' or ')}`, error,
                    others ? { body: `${others} has it now. Change that one first.` } : {});
    }
    focusOn(action.id);
}

function row(action: Action): HTMLElement {
    const warnings = shortcuts.warnings.filter((warning) => warning.action === action.id);
    const more = warnings.length - MAX_WARNINGS;
    return h('div', { class: 'vf-pref vf-shortcut', 'data-shortcut': action.id },
        h('div', { class: 'vf-pref__text' },
            h('span', { class: 'vf-pref__label' }, action.label,
                action.editors.length === 1 ? h('span', { class: 'vf-shortcut__editor' }, EDITOR[action.editors[0]]) : null),
            ...warnings.slice(0, MAX_WARNINGS).map((warning) => h('span', { class: 'vf-shortcut__warning' },
                h('i', { class: 'fas fa-triangle-exclamation', 'aria-hidden': 'true' }), ` ${warning.message}.`)),
            more > 0 ? h('span', { class: 'vf-shortcut__warning' }, `And in ${plural(more, 'more project')}.`) : null),
        h('span', { class: 'vf-shortcut__side' },
            h('span', { class: 'vf-shortcut__keys' },
                ...action.keys.length ? action.keys.map((key) => keyCaps(key)) : [h('span', { class: 'ma-muted' }, 'No key')]),
            isCustom(action) ? h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': `Reset ${action.label}`,
                'data-tip': `Back to ${action.default_keys.map(keyLabel).join(' or ') || 'no key'}`,
                onclick: () => void restore(action),
            }, 'Reset') : null,
            h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm vf-shortcut__change', 'aria-label': `Change the key of ${action.label}`,
                onclick: () => void change(action),
            }, 'Change')));
}

function render(): void {
    const wanted = search.value.trim().toLowerCase();
    const matches = (action: Action): boolean => !action.gesture && (!wanted
        || action.label.toLowerCase().includes(wanted)
        || action.keys.some((key) => keyLabel(key).toLowerCase() === wanted));
    const groups = shortcuts.groups.map((group) => ({
        group, actions: shortcuts.actions.filter((action) => action.group === group && matches(action)),
    })).filter(({ actions }) => actions.length);
    list.replaceChildren(...groups.length ? groups.map(({ group, actions }) =>
        h('section', { class: 'vf-card vf-pref-group' }, h('h2', {}, group), ...actions.map(row)))
        : [h('p', { class: 'vf-card vf-muted' }, `No action matches \u201c${search.value.trim()}\u201d.`)]);
    reset.disabled = !Object.keys(shortcuts.custom).length;
}

search.addEventListener('input', render);
onShortcutsChange(render);
reset.addEventListener('click', async () => {
    const count = Object.keys(shortcuts.custom).length;
    const sure = await vfConfirm({
        title: 'Reset every shortcut?',
        body: `${count === 1 ? 'The key you changed goes' : `The ${count} keys you changed go`} back to the default.`,
        confirm: 'Reset all',
    });
    if (!sure) return;
    try {
        await resetShortcuts();
        status.textContent = 'Defaults restored';
    } catch (error) {
        status.textContent = errorText(error);
    }
});
render();
