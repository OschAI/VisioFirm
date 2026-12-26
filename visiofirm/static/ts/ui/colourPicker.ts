/**
 * Picking a colour without the operating system's dialog: a row of swatches
 * (native radio buttons, so arrows move between them) and a hex field for
 * any other colour.
 *
 *     table.append(colourButton({ label: 'car colour', value: '#2563eb', onChange: (hex) => ... }));
 */
import { h } from '../core/dom.js';
import { normalizeHex } from '../core/colour.js';
import { placeNear, uid } from '../core/place.js';

/** VisioFirm's class colours: distinct, and legible as a thin outline on a photograph. */
const SWATCHES = ['#16a34a', '#9333ea', '#ca8a04', '#0891b2', '#dc2626', '#2563eb', '#db2777', '#64748b'];

export interface ColourOptions {
    label: string;
    value: string;
    onChange: (hex: string) => void;
    /** A button that opens nothing. */
    disabled?: boolean;
}

const HEX = /^#?[0-9a-fA-F]{6}$/;

/** The swatches and the hex field, inline. */
export function colourPicker({ label, value, onChange }: ColourOptions): HTMLFieldSetElement {
    const name = uid('vf-colour');
    const preview = h('span', { class: 'vf-colour__preview', 'aria-hidden': 'true' });
    const hex = h('input', { class: 'vf-input', type: 'text', spellcheck: 'false', 'aria-label': `${label}, hex` });
    const radios = SWATCHES.map((swatch) => h('input', { type: 'radio', name, value: swatch, 'aria-label': swatch }));

    function show(colour: string): void {
        const normal = normalizeHex(colour, value);
        hex.value = normal;
        preview.style.setProperty('--swatch', normal);
        radios.forEach((radio) => { radio.checked = radio.value === normal; });
    }
    function pick(colour: string): void {
        show(colour);
        onChange(hex.value);
    }

    radios.forEach((radio) => radio.addEventListener('change', () => pick(radio.value)));
    hex.addEventListener('change', () => {
        const typed = hex.value.trim();
        if (HEX.test(typed)) pick(typed.startsWith('#') ? typed : `#${typed}`);
        else show(value);
    });
    show(value);
    return h('fieldset', { class: 'vf-colour' },
        h('legend', { class: 'vf-sr-only' }, label),
        h('div', { class: 'vf-colour__swatches' }, ...radios.map((radio) => {
            const swatch = h('label', { class: 'vf-colour__swatch' }, radio);
            swatch.style.setProperty('--swatch', radio.value);
            return swatch;
        })),
        h('label', { class: 'vf-colour__hex' }, preview, 'Hex', hex));
}

/** A swatch that opens the picker beside it: for a table cell or a toolbar. */
export function colourButton(options: ColourOptions): HTMLElement {
    const swatch = h('button', {
        type: 'button', class: 'vf-colour__preview', 'aria-haspopup': 'dialog', 'aria-expanded': 'false',
        'aria-label': options.label, 'data-tip': options.label, disabled: options.disabled ?? false,
    });
    const panel = h('div', { class: 'vf-float vf-colour-pop', id: uid('vf-colour-pop'), role: 'dialog',
                             'aria-label': options.label });
    panel.popover = 'auto';
    // The swatch is the panel's invoker: a click toggles it, and light dismiss spares it.
    swatch.setAttribute('popovertarget', panel.id);
    swatch.style.setProperty('--swatch', normalizeHex(options.value));
    panel.append(colourPicker({
        ...options,
        onChange: (hex) => {
            swatch.style.setProperty('--swatch', hex);
            options.onChange(hex);
        },
    }));
    panel.addEventListener('toggle', (event) => {
        const open = (event as ToggleEvent).newState === 'open';
        swatch.setAttribute('aria-expanded', String(open));
        if (open) {
            placeNear(panel, swatch, 'bottom', 6, 'start');
            panel.querySelector<HTMLInputElement>('input:checked, input[type="text"]')?.focus();
        }
    });
    return h('span', {}, swatch, panel);
}
