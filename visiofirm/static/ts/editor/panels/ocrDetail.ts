/** The selected text line's language, script and legibility, below the list. */
import { h } from '../../core/dom.js';
import type { Annotation, TextMeta } from '../../core/types.js';
import { notify } from '../../ui/tray.js';
import { textMetaOf } from '../ocrRegions.js';
import { inView } from '../state/image.js';

const LANGUAGE_RE = /^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/;

type Change = (change: Partial<TextMeta>) => void;

function languageInput(current: string, change: Change): HTMLElement {
    const language = h('input', {
        type: 'text', class: 'vf-input ocr-lang', value: current, maxlength: '35',
        'aria-label': 'Language', autocomplete: 'off', spellcheck: 'false', readonly: inView.readOnly,
    });
    language.addEventListener('change', () => {
        const value = language.value.trim();
        if (value === current) return;
        if (!LANGUAGE_RE.test(value)) {
            language.value = current;
            notify({ tone: 'warn', title: 'Language must be a BCP-47 code such as en or fr-FR' });
            return;
        }
        change({ language: value });
    });
    return h('div', { class: 'ocr-detail__row' }, h('span', { class: 'ocr-detail__label' }, 'Language'), language);
}

/** One value of a few, as buttons side by side. */
function segmented<T extends string>(label: string, current: T, choices: ReadonlyArray<[T, string]>, pick: (value: T) => void): HTMLElement {
    return h('div', { class: 'ocr-detail__row' },
        h('span', { class: 'ocr-detail__label' }, label),
        h('div', { class: 'vb-segmented ocr-seg', role: 'group', 'aria-label': label },
            ...choices.map(([value, text]) => h('button', {
                type: 'button', class: value === current ? 'is-active' : '',
                'aria-pressed': String(value === current), disabled: inView.readOnly,
                onclick: () => pick(value),
            }, text))));
}

/** What the panel shows of line `number`; `change` is told what is picked. */
export function lineDetail(line: Annotation, number: number, change: Change): HTMLElement[] {
    const meta = textMetaOf(line);
    return [
        h('h3', { class: 'ocr-detail__title', id: 'ocr-detail-title' }, `Selected line · ${number}`),
        languageInput(meta.language, change),
        segmented('Script', meta.script, [['printed', 'Printed'], ['handwritten', 'Handwritten']], (script) => change({ script })),
        segmented('Legibility', meta.legibility, [
            ['legible', 'Legible'], ['partly', 'Partly'], ['illegible', 'Illegible'],
        ], (legibility) => change({ legibility })),
    ];
}
