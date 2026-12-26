/** The shortcuts card: a popover in the editor's header, filled from the actions of the tasks in hand. */
import { editorActions, onShortcutsChange, shortcuts, type Action } from './actions.js';
import { h, initPopover, requireQuery } from '../../core/dom.js';
import { keyCaps } from './keyCaps.js';

interface Row {
    text: string;
    actions: Action[];
}

/** The actions of one group, those that share a text on one row. */
function rowsOf(actions: readonly Action[]): Row[] {
    const rows = new Map<string, Row>();
    for (const action of actions) {
        if (!action.keys.length && !action.gesture) continue;
        const text = action.help || action.label;
        const row = rows.get(text) ?? { text, actions: [] };
        row.actions.push(action);
        rows.set(text, row);
    }
    return [...rows.values()];
}

function combos({ actions }: Row): string[] {
    if (actions.length > 1) return actions.map((action) => action.gesture || action.keys[0]);
    const [action] = actions;
    return action.gesture ? [action.gesture] : action.keys;
}

/** Refill the card: another task is in hand, or the keys changed. */
export function refreshShortcutsHelp(): void {
    const list = document.querySelector<HTMLElement>('.shortcuts-sidebar .shortcuts-list');
    if (!list) return;
    const actions = editorActions();
    list.replaceChildren(...shortcuts.groups.flatMap((group) => {
        const rows = rowsOf(actions.filter((action) => action.group === group));
        if (!rows.length) return [];
        return [
            h('h2', { class: 'shortcuts-group' }, group),
            ...rows.map((row) => h('div', { class: 'shortcut-item' },
                h('span', {}, row.text),
                h('span', { class: 'shortcut-keys' }, ...combos(row).map((key) => keyCaps(key))))),
        ];
    }));
}

/** Fill the card, and make it open and close. */
export function initShortcutsHelp(): void {
    const root = document.querySelector<HTMLElement>('.shortcuts-sidebar');
    if (!root) return;
    refreshShortcutsHelp();
    onShortcutsChange(refreshShortcutsHelp);
    initPopover(root);
}

/** Open or close the card. */
export function toggleShortcutsHelp(): void {
    requireQuery<HTMLButtonElement>('.shortcuts-toggle').click();
}
