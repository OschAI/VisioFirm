/** The annotation layout: how everyone sees the project's classes. */
import { call } from '../../core/api.js';
import { defaultClassColour } from '../../core/colour.js';
import { isRenderMode, RENDER_MODES, type ClassStyle, type RenderMode, type StyleConfig } from '../../core/annotypes/styles.js';
import { h, requireId } from '../../core/dom.js';
import type { AskedChange } from '../../core/types.js';
import { askForChanges, offerToAsk } from '../../ui/askForChange.js';
import { colourButton } from '../../ui/colourPicker.js';
import { initSelects } from '../../ui/select.js';
import { initSteppers } from '../../ui/stepper.js';
import { saveWith, watchUnsaved } from './cards.js';
import { allClasses, base, editStyle, isLayoutEdited, opened, settings, takeStyle, type ProjectSettings } from './state.js';

/** A class's colours are locked with the class list, but take the right to change the settings, not the list. */
const lock = opened.class_add_lock;
const fixed = lock !== null && !lock.can_ask;

const COLOURS = ['stroke_color', 'fill_color'] as const;
type Colours = Pick<ClassStyle, (typeof COLOURS)[number]>;
function coloursOf(style: ClassStyle | undefined): Colours {
    const own: Colours = {};
    for (const key of COLOURS) if (style?.[key] !== undefined) own[key] = style[key];
    return own;
}

/** The layout with the colours as they are stored, and the changes of colour to ask for instead. */
function withoutColours(style: StyleConfig): { style: StyleConfig; asked: AskedChange[] } {
    const asked: AskedChange[] = [];
    const classes = Object.fromEntries(Object.entries(style.classes).map(([name, own]) => {
        const [wanted, stored] = [coloursOf(own), coloursOf(settings.savedStyle.classes[name])];
        if (COLOURS.some((key) => wanted[key] !== stored[key])) asked.push({ action: 'recolour', name, ...wanted });
        return [name, { ...own, stroke_color: undefined, fill_color: undefined, ...stored }];
    }));
    return { style: { ...style, classes }, asked };
}

const RENDER_LABEL: Record<RenderMode, string> = { outline: 'Outline', fill: 'Fill', outline_fill: 'Outline and fill' };

interface Range { min: number; max: number; step: number }
const WIDTH: Range = { min: 1, max: 24, step: 0.5 };
const OPACITY: Range = { min: 0, max: 1, step: 0.05 };

function numberField(label: string, value: number | undefined, { min, max, step }: Range, placeholder: string,
                     set: (value: number | undefined) => void): HTMLInputElement {
    const input = h('input', {
        type: 'text', 'data-stepper': 'sm', min: String(min), max: String(max), step: String(step), placeholder, 'aria-label': label,
    });
    if (value !== undefined) input.value = String(value);
    input.addEventListener('change', () => set(input.value === '' ? undefined : Number(input.value)));
    return input;
}

function modeSelect(label: string, value: RenderMode | undefined, inherit: string | null,
                    set: (value: RenderMode | undefined) => void): HTMLSelectElement {
    const select = h('select', { class: 'vf-select', 'data-size': 'sm', 'aria-label': label });
    if (inherit !== null) select.append(h('option', { value: '' }, inherit));
    for (const mode of RENDER_MODES) select.append(h('option', { value: mode }, RENDER_LABEL[mode]));
    select.value = value ?? '';
    select.addEventListener('change', () => set(isRenderMode(select.value) ? select.value : undefined));
    return select;
}

const labelled = (text: string, control: HTMLElement): HTMLElement => h('label', {}, text, control);

function defaultFields(): HTMLElement[] {
    const { defaults, selected, preannotation } = settings.style;
    return [
        labelled('Draw', modeSelect('Draw', defaults.render_mode, null,
            (mode) => editStyle((style) => { style.defaults.render_mode = mode ?? style.defaults.render_mode; }))),
        labelled('Line width', numberField('Line width', defaults.stroke_width, WIDTH, '',
            (width) => editStyle((style) => { style.defaults.stroke_width = width ?? 2; }))),
        labelled('Fill opacity', numberField('Fill opacity', defaults.fill_opacity, OPACITY, '',
            (opacity) => editStyle((style) => { style.defaults.fill_opacity = opacity ?? 0.16; }))),
        labelled('Selected line width', numberField('Selected line width', selected.stroke_width, WIDTH, '',
            (width) => editStyle((style) => { style.selected.stroke_width = width ?? 3; }))),
        labelled('Suggestion fill opacity', numberField('Suggestion fill opacity', preannotation.fill_opacity, OPACITY, '',
            (opacity) => editStyle((style) => { style.preannotation.fill_opacity = opacity ?? 0.08; }))),
    ];
}

function classRow(name: string, index: number): HTMLElement {
    const own = settings.style.classes[name] ?? {};
    const { defaults } = settings.style;
    const set = (change: Partial<typeof own>): void => editStyle((style) => { style.classes[name] = { ...style.classes[name], ...change }; });
    return h('tr', { 'data-class': name },
        h('td', {}, name),
        h('td', {}, colourButton({
            label: `${name} colour`, value: own.stroke_color ?? defaultClassColour(index),
            onChange: (colour) => set({ stroke_color: colour }), disabled: fixed,
        })),
        h('td', {}, numberField(`${name} line width`, own.stroke_width, WIDTH, String(defaults.stroke_width),
            (width) => set({ stroke_width: width }))),
        h('td', {}, numberField(`${name} fill opacity`, own.fill_opacity, OPACITY, String(defaults.fill_opacity),
            (opacity) => set({ fill_opacity: opacity }))),
        h('td', {}, modeSelect(`${name} draw`, own.render_mode, 'Default', (mode) => set({ render_mode: mode }))),
        h('td', {}, h('button', {
            type: 'button', class: 'vf-btn vf-btn--ghost vf-btn--sm', 'data-tip': 'Back to the defaults',
            onclick: () => { editStyle((style) => { style.classes[name] = fixed ? coloursOf(settings.savedStyle.classes[name]) : {}; }); renderLayout(); },
        }, 'Reset')));
}

export function renderLayout(): void {
    const [defaults, classes] = [requireId('layout-defaults'), requireId('layout-classes')];
    defaults.replaceChildren(...defaultFields());
    classes.replaceChildren(...allClasses().map(classRow));
    for (const part of [defaults, classes]) {
        initSelects(part);
        initSteppers(part);
    }
}

/** `saved` is called with the layout saved: the classes' colours follow it. */
export function initLayout(saved: () => void): void {
    const button = requireId<HTMLButtonElement>('layout-save');
    watchUnsaved(isLayoutEdited);
    button.addEventListener('click', () => void saveWith(button, 'layout-feedback', async () => {
        const sent = structuredClone(settings.style);
        const { style: stored, asked } = lock ? withoutColours(sent) : { style: sent, asked: [] };
        try {
            const { annotation_style: style } = await call<ProjectSettings>('PATCH', `${base}/settings`, { annotation_style: stored });
            takeStyle(style, sent);
        } catch (error) {
            // Locked since the page opened.
            if (!await offerToAsk(opened.project, error)) throw error;
            throw new Error('Not saved: the colours of the classes are locked. Read the page again to save the rest.');
        }
        renderLayout();
        saved();
        if (lock && asked.length) await askForChanges(opened.project, lock, asked);
    }));
    renderLayout();
}
