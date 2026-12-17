/**
 * Personal display preferences (``visiofirm.schemas.Preferences``).
 *
 * The page carries them from the server, so the first frame is already drawn
 * with them. A change is shown at once, saved through the API, and passed to
 * every other open VisioFirm tab: an editor open beside the settings page
 * follows it without a reload.
 */

import { vfConfirm } from './ui/dialog.js';
import { call } from './assistantApi.js';
import { byId, errorText, h, initPopover, query, readConfig } from './dom.js';
import { asPercent, asPixels, bindSlider } from './slider.js';

export interface Preferences {
    annotation_opacity: number;
    annotation_thickness: number;
    prediction_opacity: number;
    prediction_thickness: number;
    prediction_outline: 'dashed' | 'dotted' | 'solid';
    show_labels: boolean;
    show_confidence: boolean;
    label_font_size: number;
    handle_size: number;
    crosshair: boolean;
    dim_unselected: boolean;
    initial_zoom: 'fit' | 'actual';
    autosave: boolean;
    confirm_delete: boolean;
    browser_layout: 'grid' | 'list';
    thumbnail_size: 'small' | 'medium' | 'large';
    /** The workspace the dashboard shows and new projects go to; null for all. */
    workspace: string | null;
}

type KeysOf<V> = { [K in keyof Preferences]: Preferences[K] extends V ? K : never }[keyof Preferences];
type NumberKey = KeysOf<number>;
type BooleanKey = KeysOf<boolean>;
type ChoiceKey = Exclude<keyof Preferences, NumberKey | BooleanKey>;

export let preferences = readConfig<Preferences>('vf-preferences');

const listeners: Array<() => void> = [];
const channel = new BroadcastChannel('vf-preferences');

function apply(next: Preferences): void {
    preferences = next;
    for (const listener of listeners) listener();
}

channel.addEventListener('message', (event: MessageEvent<Preferences>) => apply(event.data));

/** Called after every change, from this tab or another. */
export function onPreferencesChange(listener: () => void): void {
    listeners.push(listener);
}

/** Show a change now, without saving it: a slider being dragged. */
function previewPreferences(changes: Partial<Preferences>): void {
    apply({ ...preferences, ...changes });
}

export async function savePreferences(changes: Partial<Preferences>): Promise<void> {
    const saved = await call<Preferences>('PATCH', '/me/preferences', changes);
    apply(saved);
    channel.postMessage(saved);
}

export async function resetPreferences(): Promise<void> {
    const saved = await call<Preferences>('DELETE', '/me/preferences');
    apply(saved);
    channel.postMessage(saved);
}

// ---------------------------------------------------------------------- the form

/** One setting's row: its control, wired to preview while it moves and save when it settles. */
interface Field {
    key: keyof Preferences;
    label: string;
    hint: string;
    control(save: (changes: Partial<Preferences>) => void): HTMLElement;
}


function range(key: NumberKey, label: string, hint: string, min: number, max: number, step: number,
               format: (value: number) => string): Field {
    return {
        key, label, hint,
        control(save) {
            const output = h('output', { class: 'vf-slider-value' });
            const input = h('input', {
                type: 'range', class: 'vf-slider', min: String(min), max: String(max), step: String(step),
                value: String(preferences[key]), 'aria-label': label, 'data-pref': key,
            });
            bindSlider(input, output, format);
            const change = (): Partial<Preferences> => {
                const values: Partial<Preferences> = {};
                values[key] = Number(input.value);
                return values;
            };
            input.addEventListener('input', () => previewPreferences(change()));
            input.addEventListener('change', () => save(change()));
            return h('span', { class: 'vf-slider-field' }, input, output);
        },
    };
}

function toggle(key: BooleanKey, label: string, hint: string): Field {
    return {
        key, label, hint,
        control(save) {
            const input = h('input', { type: 'checkbox', 'aria-label': label, 'data-pref': key });
            input.checked = preferences[key];
            input.addEventListener('change', () => {
                const values: Partial<Preferences> = {};
                values[key] = input.checked;
                save(values);
            });
            return h('label', { class: 'vf-switch' }, input, h('span', {}));
        },
    };
}

function choice<K extends ChoiceKey>(
    key: K, label: string, hint: string, options: ReadonlyArray<readonly [Preferences[K], string]>,
): Field {
    return {
        key, label, hint,
        control(save) {
            const group = h('span', { class: 'vb-segmented', role: 'group', 'aria-label': label, 'data-pref': key });
            for (const [value, text] of options) {
                const button = h('button', { type: 'button', 'data-value': value }, text);
                button.classList.toggle('is-active', preferences[key] === value);
                button.addEventListener('click', () => {
                    group.querySelectorAll('button').forEach((b) => b.classList.toggle('is-active', b === button));
                    const values: Partial<Preferences> = {};
                    values[key] = value;
                    save(values);
                });
                group.append(button);
            }
            return group;
        },
    };
}

export const PREFERENCE_GROUPS: ReadonlyArray<{ title: string; icon: string; fields: Field[] }> = [
    {
        title: 'Annotations', icon: 'fa-vector-square', fields: [
            range('annotation_opacity', 'Opacity', 'Fade your annotations to see the image under them.',
                  0.1, 1, 0.05, asPercent),
            range('annotation_thickness', 'Line thickness', "Scales the line width the project's layout sets.",
                  0.25, 4, 0.25, asPercent),
        ],
    },
    {
        title: 'Predictions', icon: 'fa-robot', fields: [
            range('prediction_opacity', 'Opacity', 'Model and agent proposals waiting for review.', 0.1, 1, 0.05, asPercent),
            range('prediction_thickness', 'Line thickness', "Scales the project's line width for predictions.",
                  0.25, 4, 0.25, asPercent),
            choice('prediction_outline', 'Outline', 'How a prediction is told apart from an annotation.',
                   [['dashed', 'Dashed'], ['dotted', 'Dotted'], ['solid', 'Solid']]),
        ],
    },
    {
        title: 'Labels', icon: 'fa-tag', fields: [
            toggle('show_labels', 'Show labels', 'Write the class beside every shape, not only on hover.'),
            toggle('show_confidence', 'Show confidence', "Add a prediction's confidence to its label."),
            range('label_font_size', 'Label size', 'Text size of labels and the hover tag.', 9, 28, 1, asPixels),
        ],
    },
    {
        title: 'Editing', icon: 'fa-pen', fields: [
            range('handle_size', 'Handle size', 'Vertices and resize handles of the selected shape.', 2, 14, 1, asPixels),
            toggle('crosshair', 'Crosshair', 'Guide lines across the image at the pointer.'),
            toggle('dim_unselected', 'Dim unselected', 'Fade every shape but the selected one.'),
            choice('initial_zoom', 'Open images', 'Each image opens fitted to the view, or at 100%.',
                   [['fit', 'Fit'], ['actual', '100%']]),
            toggle('autosave', 'Autosave', 'Save your edits as a draft when you move to another image.'),
            toggle('confirm_delete', 'Confirm delete', 'Ask before the Delete key removes a shape.'),
        ],
    },
    {
        title: 'Image browser', icon: 'fa-table-cells', fields: [
            choice('browser_layout', 'Layout', 'How the image browser opens.', [['grid', 'Grid'], ['list', 'List']]),
            choice('thumbnail_size', 'Thumbnails', 'Size of the images in the grid.',
                   [['small', 'Small'], ['medium', 'Medium'], ['large', 'Large']]),
        ],
    },
];

/**
 * The rows of some settings, saving as they change. ``status`` reports
 * "Saved" or the server's refusal.
 */
export function preferenceRows(fields: readonly Field[], status: HTMLElement): HTMLElement[] {
    const save = (changes: Partial<Preferences>): void => {
        status.textContent = 'Saving…';
        savePreferences(changes).then(
            () => { status.textContent = 'Saved'; },
            (error: unknown) => { status.textContent = errorText(error); },
        );
    };
    return fields.map((field) => h('div', { class: 'vf-pref' },
        h('div', { class: 'vf-pref__text' },
            h('span', { class: 'vf-pref__label' }, field.label),
            h('span', { class: 'vf-pref__hint' }, field.hint)),
        field.control(save)));
}

/** The settings worth a click from inside the editor; the rest are on the settings page. */
const QUICK: ReadonlyArray<keyof Preferences> = [
    'annotation_opacity', 'annotation_thickness', 'prediction_opacity', 'prediction_outline',
    'show_labels', 'show_confidence', 'dim_unselected', 'crosshair',
];

/** Fill an editor's Display menu (``_display_popover.html``) and make it open and close. */
export function mountDisplayPopover(): void {
    const root = byId('display-popover');
    if (!root) return;
    const status = query('.vf-display-panel__status', root);
    query('.vf-display-panel__rows', root).replaceChildren(...PREFERENCE_GROUPS.flatMap((group) => {
        const fields = group.fields.filter(field => QUICK.includes(field.key));
        return fields.length ? [h('p', { class: 'vf-display-panel__legend' }, group.title), ...preferenceRows(fields, status)] : [];
    }));
    initPopover(root);
}

/** Whether a shape may go: always, unless the person asked to be asked first. */
export async function deleteConfirmed(label: string): Promise<boolean> {
    return !preferences.confirm_delete
        || vfConfirm({ title: `Delete this “${label}” annotation?`, confirm: 'Delete', danger: true });
}
