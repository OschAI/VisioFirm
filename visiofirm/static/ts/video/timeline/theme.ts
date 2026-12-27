/** The colours of the timeline: the page's own, and those of values and marks. */
import { colourNamed, onThemeChange } from '../../core/theme.js';
import type { AttributeDef } from '../../core/types.js';
import { attributeText } from '../tracks.js';
import { colourOf } from '../state/page.js';
import { requestTimeline } from '../state/redraw.js';

export const FONT = 'Inter, system-ui, sans-serif';
const PALETTE = ['#2563eb', '#0e7490', '#d97706', '#65a30d', '#7c3aed', '#db2777', '#475569', '#b45309'];

const read = () => ({
    accent: colourNamed('--vf-accent'),
    danger: colourNamed('--vf-danger'),
    ink2: colourNamed('--vf-ink-2'),
    ink3: colourNamed('--vf-ink-3'),
    ink4: colourNamed('--vf-ink-4'),
    line: colourNamed('--vf-line'),
    strongLine: colourNamed('--vf-line-strong'),
    surface: colourNamed('--vf-surface') || '#fff',
    surface2: colourNamed('--vf-surface-2'),
});

export const theme = read();
onThemeChange(() => {
    Object.assign(theme, read());
    requestTimeline();
});

/** Always the same colour for the same text. */
function anyColour(text: string): string {
    let hash = 0;
    for (let i = 0; i < text.length; i++) hash = (hash * 31 + text.charCodeAt(i)) % 997;
    return PALETTE[hash % PALETTE.length];
}

export const markColour = (label: string): string => colourOf(label, anyColour(label));

/** The colour of an attribute's value; empty for none. */
export function valueColour({ options }: AttributeDef, value: unknown): string {
    if (value === undefined || value === null || value === '') return '';
    const place = typeof value === 'string' ? options?.indexOf(value) ?? -1 : -1;
    return place >= 0 ? PALETTE[place % PALETTE.length] : anyColour(attributeText(value));
}
