/**
 * A key as it is drawn everywhere: one cap for each key of the combination.
 * Whatever shows a key (a tooltip, a label, a hint, the palette) draws it here.
 */
import { h } from '../../core/dom.js';
import { keyParts } from '../../core/keys.js';

/** `ctrl+z` as caps; `hidden` from a screen reader where the text beside it says the same. */
export function keyCaps(combo: string, { className = '', hidden = false } = {}): HTMLElement {
    return h('span', { class: `vf-keys${className && ` ${className}`}`, 'aria-hidden': hidden ? 'true' : false },
        ...keyParts(combo).flatMap((part, index) => [index ? '+' : null, h('kbd', { class: 'vf-kbd' }, part)]));
}
