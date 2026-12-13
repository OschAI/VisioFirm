import { initPopover, query } from './dom.js';
import { setupType } from './globals.js';

export type Shortcut = [keys: string[], action: string];

const COMMON: Shortcut[] = [
    [['Ctrl', 'S'], 'Approve and save'],
    [['\u2190'], 'Previous image'],
    [['\u2192'], 'Next image'],
    [['1\u20139'], 'Pick a label'],
    [['S'], 'Select tool'],
    [['Ctrl', 'Z'], 'Undo'],
    [['Delete'], 'Delete selected'],
    [['Ctrl', 'D'], 'Duplicate selected'],
    [['Ctrl', 'C'], 'Copy annotations'],
    [['Ctrl', 'V'], 'Paste annotations'],
    [['Ctrl', 'A'], 'Deselect'],
    [['Ctrl', 'Arrow'], 'Nudge selected'],
    [['Wheel'], 'Zoom'],
    [['Alt', 'Wheel'], 'Fine zoom'],
    [['Shift', 'Drag'], 'Pan'],
    [['Space'], 'Reset the view'],
    [['G'], 'Toggle the grid'],
];

const BY_SETUP: Record<string, Shortcut[]> = {
    'Bounding Box': [
        [['R'], 'Rectangle tool'],
    ],
    'Oriented Bounding Box': [
        [['R'], 'Rectangle tool'],
        [['R', 'Move'], 'Rotate the selected box'],
    ],
    'Segmentation': [
        [['P'], 'Polygon tool'],
        [['Ctrl', 'Click'], 'Add a point to the selected polygon'],
        [['Esc'], 'Close the polygon'],
    ],
};

/** The shortcuts card: a popover in the editor's header, closed by default. */
export function initShortcutsHelp(): void {
    renderShortcuts([...COMMON, ...(BY_SETUP[setupType] ?? [])]);
}

/** Fill the header's shortcuts popover with these rows. */
export function renderShortcuts(shortcuts: Shortcut[]): void {
    const root = document.querySelector<HTMLElement>('.shortcuts-sidebar');
    if (!root) return;
    const list = query('.shortcuts-list', root);
    for (const [keys, action] of shortcuts) {
        const row = document.createElement('div');
        row.className = 'shortcut-item';
        const combo = document.createElement('span');
        combo.className = 'shortcut-keys';
        keys.forEach((key, i) => {
            if (i) combo.append(' + ');
            const kbd = document.createElement('kbd');
            kbd.textContent = key;
            combo.append(kbd);
        });
        const label = document.createElement('span');
        label.textContent = action;
        row.append(label, combo);
        list.append(row);
    }
    initPopover(root);
}
