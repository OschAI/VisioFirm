/**
 * The controls of the display preferences, for the settings page and the
 * editors' Display menu, and the question before a shape is deleted.
 */

import { byId, errorText, h, initPopover, requireQuery, setPicked } from '../core/dom.js';
import { preferences, previewPreferences, savePreferences, type Preferences } from '../core/preferences.js';
import { asPercent, asPixels, bindSlider } from './slider.js';
import { vfConfirm } from './dialog.js';

type KeysOf<V> = { [K in keyof Preferences]: Preferences[K] extends V ? K : never }[keyof Preferences];
type NumberKey = KeysOf<number>;
type BooleanKey = KeysOf<boolean>;
type ChoiceKey = Exclude<keyof Preferences, NumberKey | BooleanKey | 'tours_seen' | 'workspace'>;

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
                setPicked(button, preferences[key] === value);
                button.addEventListener('click', () => {
                    group.querySelectorAll('button').forEach((b) => setPicked(b, b === button));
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
        title: 'Appearance', icon: 'fa-circle-half-stroke', fields: [
            choice('theme', 'Theme', 'The look of every page. Your computer may change it between day and night.',
                   [['light', 'Light'], ['dark', 'Dark'], ['system', 'Like my computer']]),
        ],
    },
    {
        title: 'Annotations', icon: 'fa-vector-square', fields: [
            range('annotation_opacity', 'Opacity', 'Fade your annotations to see the image under them.',
                  0.1, 1, 0.05, asPercent),
            range('annotation_thickness', 'Line thickness', "Scales the line width the project's layout sets.",
                  0.25, 4, 0.25, asPercent),
        ],
    },
    {
        title: 'Suggestions', icon: 'fa-robot', fields: [
            range('prediction_opacity', 'Opacity', 'What models and agents suggest, waiting for review.', 0.1, 1, 0.05, asPercent),
            range('prediction_thickness', 'Line thickness', "Scales the project's line width for suggestions.",
                  0.25, 4, 0.25, asPercent),
            choice('prediction_outline', 'Outline', 'How a suggestion is told apart from an annotation.',
                   [['dashed', 'Dashed'], ['dotted', 'Dotted'], ['solid', 'Solid']]),
        ],
    },
    {
        title: 'Class names', icon: 'fa-tag', fields: [
            toggle('show_labels', 'Show class names', 'Write the class beside every shape, not only on hover.'),
            toggle('show_confidence', 'Show confidence', "Add a suggestion's confidence to its class name."),
            range('label_font_size', 'Name size', 'Text size of the class names and the hover tag.', 9, 28, 1, asPixels),
        ],
    },
    {
        title: 'Editing', icon: 'fa-pen', fields: [
            range('handle_size', 'Handle size', 'Vertices and resize handles of the selected shape.', 2, 14, 1, asPixels),
            toggle('crosshair', 'Crosshair', 'Guide lines across the image at the pointer.'),
            toggle('dim_unselected', 'Dim unselected', 'Fade every shape but the selected one.'),
            choice('initial_zoom', 'Open images', 'Each image opens fitted to the view, or at 100%.',
                   [['fit', 'Fit'], ['actual', '100%']]),
            toggle('autosave', 'Autosave', 'Save your edits as a draft a second after the last one, and when you leave the image or the video. What is approved waits for your own save.'),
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
    'theme',
    'annotation_opacity', 'annotation_thickness', 'prediction_opacity', 'prediction_outline',
    'show_labels', 'show_confidence', 'dim_unselected', 'crosshair',
];

/** Fill an editor's Display menu (``_display_popover.html``) and make it open and close. */
export function mountDisplayPopover(): void {
    const root = byId('display-popover');
    if (!root) return;
    const status = requireQuery('.vf-display-panel__status', root);
    requireQuery('.vf-display-panel__rows', root).replaceChildren(...PREFERENCE_GROUPS.flatMap((group) => {
        const fields = group.fields.filter(field => QUICK.includes(field.key));
        return fields.length ? [h('p', { class: 'vf-display-panel__legend' }, group.title), ...preferenceRows(fields, status)] : [];
    }));
    initPopover(root);
}

/** Whether a shape or a whole track may go: always, unless the person asked to be asked first. */
export async function deleteConfirmed(label: string, what = 'annotation'): Promise<boolean> {
    return !preferences.confirm_delete
        || vfConfirm({ title: `Delete this “${label}” ${what}?`, confirm: 'Delete', danger: true });
}
