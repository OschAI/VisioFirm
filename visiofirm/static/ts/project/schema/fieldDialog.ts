/** The dialog that defines a field: an item's own, or an attribute of a class. */
import { h } from '../../core/dom.js';
import { keyLabel } from '../../core/keys.js';
import type { AttributeDef, AttributeType, JsonValue, ShowIf, TaskDoc } from '../../core/types.js';
import { attributeLabel, hotkeyOf } from '../../ui/fields/index.js';
import { FIELD_TYPE_LABELS } from '../../ui/fields/schema.js';
import { isEdited } from './state.js';
import { checkbox, checkRow, labelled, numberField, openForm, selectField, textField, type Entry } from './formDialog.js';

export interface FieldDialogOptions {
    title: string;
    defn: AttributeDef;
    mode: 'item' | 'attribute';
    video: boolean;
    /** The other fields beside it: its key must differ, and it can depend on one. */
    siblings: readonly AttributeDef[];
    tasks: readonly TaskDoc[];
}

const TYPES: ReadonlyArray<readonly [AttributeType, string]> = [
    ['select', 'Choice'], ['multi', 'Multi-choice'], ['bool', 'Boolean'], ['number', 'Number'], ['count', 'Count'],
    ['rating', 'Rating'], ['text', 'Text'], ['date', 'Date'], ['datetime', 'Date-time'],
];
const CHOICES: readonly AttributeType[] = ['select', 'choice', 'multi'];
const NUMBERS: readonly AttributeType[] = ['number', 'count', 'rating'];
const TOLERANT: readonly AttributeType[] = [...NUMBERS, 'text', 'date', 'datetime'];
const isTruth = (type: AttributeType): boolean => type === 'bool' || type === 'boolean';

/** The entries of a comma separated list. */
const entriesOf = (text: string): string[] => text.split(',').map((item) => item.trim()).filter(Boolean);

function readDefault({ type }: AttributeDef, text: string): JsonValue | undefined {
    if (text === '') return undefined;
    if (isTruth(type)) {
        if (text === 'true' || text === '1') return true;
        if (text === 'false' || text === '0') return false;
        throw new Error('Default must be true or false');
    }
    if (NUMBERS.includes(type)) {
        const value = Number(text);
        if (!Number.isFinite(value)) throw new Error('Default must be a number');
        return value;
    }
    return type === 'multi' ? entriesOf(text) : text;
}

export function defaultText(value: unknown): string {
    if (value === undefined || value === null) return '';
    if (Array.isArray(value)) return value.join(', ');
    return String(value);
}

/** The value another field must have, as that field's type has it. */
function readCondition(type: AttributeType, text: string): JsonValue {
    if (isTruth(type)) return text === 'true' || text === '1';
    if (!NUMBERS.includes(type)) return text;
    if (!Number.isFinite(Number(text))) throw new Error('The value of a number field must be a number');
    return Number(text);
}

function conditionText(condition: ShowIf | null | undefined): string {
    // The server names both, and the one that is not used is null.
    if (condition?.in) return condition.in.map(String).join(', ');
    return defaultText(condition?.equals);
}

function hotkeyEntries(defn: AttributeDef, item: boolean): Entry[] {
    const digits = [...'123456789'];
    const entries: Entry[] = [['', 'None'], ...(item
        ? ['shift', 'alt'].flatMap((modifier) => digits.map((digit): Entry => [`${modifier}+${digit}`, keyLabel(`${modifier}+${digit}`)]))
        : digits.map((digit): Entry => [digit, keyLabel(`alt+${digit}`)]))];
    if (defn.hotkey && !entries.some(([value]) => value === defn.hotkey)) entries.push([defn.hotkey, keyLabel(hotkeyOf(defn) ?? '')]);
    return entries;
}

/** The fields that a condition can be on: also the one it is on already, whatever that is by now. */
function conditionEntries({ defn, siblings }: FieldDialogOptions): Entry[] {
    const keys = siblings.filter(({ type }) => type !== 'multi').map(({ key }) => key);
    const own = defn.show_if?.field;
    if (own && !keys.includes(own)) keys.push(own);
    return [['', 'Always shown'], ...keys.map((key): Entry => [key, attributeLabel(key)])];
}

/** Every control of the form, holding what `defn` says. */
function controlsOf(options: FieldDialogOptions) {
    const { defn, mode, tasks } = options;
    const known = TYPES.some(([type]) => type === defn.type);
    return {
        key: textField('Name', defn.key, { spellcheck: 'false', placeholder: 'time_of_day' }),
        type: selectField('Type', known ? TYPES : [...TYPES, [defn.type, FIELD_TYPE_LABELS[defn.type] ?? defn.type]], defn.type),
        options: textField('Values', (defn.options ?? []).join(', '), { placeholder: 'day, dusk, night' }),
        required: checkbox('Required', Boolean(defn.required)),
        hotkey: selectField('Hotkey', hotkeyEntries(defn, mode === 'item'), defn.hotkey ?? ''),
        scope: selectField('Scope', [['frame', 'Frame'], ['track', 'Track']], defn.scope ?? 'frame'),
        group: textField('Group', defn.group ?? '', { placeholder: 'Context' }),
        description: textField('Description', defn.description ?? '', { placeholder: 'Optional help text' }),
        preset: textField('Default value', defaultText(defn.default), { placeholder: 'Optional' }),
        presetFrom: textField('Default from metadata', defn.default_from ?? '', { placeholder: 'meta.device' }),
        min: numberField('Minimum', defn.min),
        max: numberField('Maximum', defn.max),
        pattern: textField('Pattern', defn.pattern ?? '', { class: 'vf-input vf-mono', placeholder: '[A-Z]{2}[0-9]{2}' }),
        tolerance: numberField('Tolerance', defn.tolerance),
        shownWhen: selectField('Show when field', conditionEntries(options), defn.show_if?.field ?? ''),
        shownValue: textField('Show when value', conditionText(defn.show_if), { placeholder: 'Value' }),
        derived: selectField('Derive from event task', [['', 'Not derived'],
            ...tasks.filter(({ type }) => type === 'event').map((task): Entry => [task.key, task.name ?? task.key])], defn.derive?.task ?? ''),
        derivedMode: selectField('Derive mode', [['must_match', 'Must match'], ['suggest', 'Suggest only']], defn.derive?.mode ?? 'must_match'),
    };
}

type Controls = ReturnType<typeof controlsOf>;

/** The type picked: one of ours, or the one it had. */
const typeOf = (controls: Controls, defn: AttributeDef): AttributeType =>
    TYPES.find(([type]) => type === controls.type.value)?.[0] ?? defn.type;

/** The settings that only some fields have. */
const SETTINGS = ['options', 'scope', 'presetFrom', 'min', 'max', 'pattern', 'tolerance', 'shownWhen', 'shownValue', 'derived', 'derivedMode'] as const;
type Setting = typeof SETTINGS[number];

/** Which of them a field of the type picked has. */
function settingsFor(controls: Controls, { defn, mode, video, siblings }: FieldDialogOptions): Record<Setting, boolean> {
    const type = typeOf(controls, defn);
    const derived = mode === 'item' && type === 'count';
    return {
        options: CHOICES.includes(type),
        min: NUMBERS.includes(type),
        max: NUMBERS.includes(type),
        pattern: type === 'text',
        tolerance: TOLERANT.includes(type),
        scope: video && mode === 'attribute',
        presetFrom: mode === 'item',
        derived,
        derivedMode: derived && controls.derived.value !== '',
        shownWhen: siblings.length > 0,
        shownValue: siblings.length > 0 && controls.shownWhen.value !== '',
    };
}

/** The form in its rows; a row without a use for the type picked is hidden. */
function layOut(controls: Controls, options: FieldDialogOptions): HTMLElement {
    const rows: Record<Setting, HTMLElement> = {
        options: labelled('Values', controls.options, 'What can be chosen, with commas between.'),
        scope: labelled('Scope', controls.scope, 'Video tracks keep one value; frames one per frame.'),
        presetFrom: labelled('Default from metadata', controls.presetFrom, 'e.g. meta.device fills an empty field from the item\'s metadata.'),
        min: labelled('Minimum', controls.min),
        max: labelled('Maximum', controls.max),
        pattern: labelled('Pattern', controls.pattern, 'Regular expression a text value must match whole.'),
        tolerance: labelled('Agreement tolerance', controls.tolerance, 'Numbers and dates in days; ratings ±k.'),
        shownWhen: labelled('Show only when', controls.shownWhen),
        shownValue: labelled('Equals', controls.shownValue),
        derived: labelled('Derive count from events', controls.derived),
        derivedMode: labelled('Derive mode', controls.derivedMode),
    };
    const show = (): void => {
        const uses = settingsFor(controls, options);
        for (const setting of SETTINGS) rows[setting].hidden = !uses[setting];
    };
    for (const control of [controls.type, controls.shownWhen, controls.derived]) control.addEventListener('change', show);
    show();
    const more = h('div', { class: 'vf-sdialog__grid' },
        checkRow('Required', controls.required),
        labelled('Hotkey', controls.hotkey),
        rows.scope,
        labelled('Group', controls.group, 'Item fields with group "Tags" appear in the editor\'s bottom bar.'),
        labelled('Description', controls.description),
        labelled('Default', controls.preset),
        rows.presetFrom, rows.min, rows.max, rows.pattern, rows.tolerance,
        rows.shownWhen, rows.shownValue, rows.derived, rows.derivedMode);
    return h('div', {},
        h('div', { class: 'vf-sdialog__grid' },
            labelled('Name', controls.key, 'Its key in exports: a space becomes an underscore.'), labelled('Type', controls.type), rows.options),
        h('details', { class: 'vf-sdialog__more', open: isSet(options.defn) }, h('summary', {}, 'More settings'), more));
}

/** Whether a field has more than a name, a type and its values. */
const isSet = ({ key, type, options, required, scope, ...others }: AttributeDef): boolean =>
    Boolean(required) || scope === 'track' || Object.values(others).some((value) => value !== undefined && value !== null && value !== '');

// ------------------------------------------------------------ reading the form

type Control = HTMLInputElement | HTMLSelectElement;
const valueOf = (control: Control): string | boolean =>
    (control instanceof HTMLInputElement && control.type === 'checkbox' ? control.checked : control.value);

/** Tells whether any of some controls holds something else than when the dialog opened. */
type IsTouched = (...some: Control[]) => boolean;
function watchTouches(controls: Controls): IsTouched {
    const before = new Map<Control, string | boolean>(Object.values(controls).map((control) => [control, valueOf(control)]));
    return (...some) => some.some((control) => valueOf(control) !== before.get(control));
}

function readKey(input: HTMLInputElement, { siblings }: FieldDialogOptions): string {
    const key = input.value.trim().replace(/\s+/g, '_');
    if (!/^[a-zA-Z_][a-zA-Z0-9_-]{0,63}$/.test(key)) {
        throw new Error('The name starts with a letter or underscore and uses letters, digits, _ or -.');
    }
    if (siblings.some((other) => other.key === key)) throw new Error(`Another field already has the name "${key}"`);
    return key;
}

function readOptions(input: HTMLInputElement): string[] {
    const options = entriesOf(input.value);
    if (!options.length) throw new Error('A choice or multi-choice field needs at least one value');
    if (new Set(options).size !== options.length) throw new Error('Each value can be there once only');
    return options;
}

function readNumber(input: HTMLInputElement, label: string): number | undefined {
    const text = input.value.trim();
    if (text === '') return undefined;
    const value = Number(text);
    if (!Number.isFinite(value)) throw new Error(`${label} must be a number`);
    return value;
}

function readShowIf({ shownWhen, shownValue }: Controls, key: string, { defn, siblings }: FieldDialogOptions): ShowIf {
    const field = shownWhen.value;
    if (field === key) throw new Error('A field cannot depend on itself');
    const text = shownValue.value.trim();
    if (!text) throw new Error('Give the value the other field must have');
    const type = siblings.find((other) => other.key === field)?.type ?? 'text';
    // A comma parts the values, but in a text field may be part of one: there only a list stays a list.
    const parted = type !== 'text' || (defn.show_if?.field === field && Boolean(defn.show_if.in));
    if (parted && text.includes(',')) return { field, in: entriesOf(text).map((one) => readCondition(type, one)) };
    return type === 'multi' ? { field, in: [text] } : { field, equals: readCondition(type, text) };
}

/** The settings that mean something for some types only: another type starts without them. */
const OF_TYPE = ['options', 'min', 'max', 'pattern', 'tolerance', 'derive', 'default'] as const;

/**
 * The field as the form says it; throws what is wrong with it. What the form
 * does not show, does not know or nobody touched stays as it was.
 */
function readField(controls: Controls, options: FieldDialogOptions, isTouched: IsTouched): AttributeDef {
    const { defn } = options;
    const uses = settingsFor(controls, options);
    const textOf = (input: HTMLInputElement): string | undefined => input.value.trim() || undefined;
    const out: AttributeDef = { ...defn, key: readKey(controls.key, options), type: typeOf(controls, defn) };
    const retyped = out.type !== defn.type;
    if (retyped) for (const setting of OF_TYPE) delete out[setting];
    if (uses.options) out.options = isTouched(controls.options) || !defn.options?.length ? readOptions(controls.options) : defn.options;
    if (isTouched(controls.required)) out.required = controls.required.checked;
    if (isTouched(controls.hotkey)) out.hotkey = controls.hotkey.value || undefined;
    if (uses.scope && (isTouched(controls.scope) || !defn.scope)) out.scope = controls.scope.value === 'track' ? 'track' : 'frame';
    if (isTouched(controls.group)) out.group = textOf(controls.group);
    if (isTouched(controls.description)) out.description = textOf(controls.description);
    if (retyped || isTouched(controls.preset)) out.default = readDefault(out, controls.preset.value.trim());
    if (uses.presetFrom && isTouched(controls.presetFrom)) {
        out.default_from = textOf(controls.presetFrom);
        if (out.default_from && !/^meta\.[a-zA-Z_][a-zA-Z0-9_-]{0,63}$/.test(out.default_from)) throw new Error('Default from metadata reads meta.<key>');
    }
    if (uses.min && (retyped || isTouched(controls.min))) out.min = readNumber(controls.min, 'Minimum');
    if (uses.max && (retyped || isTouched(controls.max))) out.max = readNumber(controls.max, 'Maximum');
    if (typeof out.min === 'number' && typeof out.max === 'number' && out.min > out.max) throw new Error('Minimum must not be greater than maximum');
    if (uses.pattern && isTouched(controls.pattern)) out.pattern = textOf(controls.pattern);
    if (uses.tolerance && (retyped || isTouched(controls.tolerance))) out.tolerance = readNumber(controls.tolerance, 'Tolerance');
    if (uses.shownWhen && isTouched(controls.shownWhen, controls.shownValue)) {
        out.show_if = uses.shownValue ? readShowIf(controls, out.key, options) : undefined;
    }
    if (uses.derived && isTouched(controls.derived, controls.derivedMode)) {
        out.derive = uses.derivedMode
            ? { task: controls.derived.value, mode: controls.derivedMode.value === 'suggest' ? 'suggest' : 'must_match' } : undefined;
    }
    return out;
}

/** Ask for a field; undefined when the dialog is left. */
export function openFieldDialog(options: FieldDialogOptions): Promise<AttributeDef | undefined> {
    const controls = controlsOf(options);
    const isTouched = watchTouches(controls);
    return openForm({
        title: options.title,
        intro: options.mode === 'item' ? 'A typed value asked once for every item.' : 'Shown when an object of this class is selected.',
        content: layOut(controls, options),
        submit: isEdited() ? 'Add to the unsaved changes' : 'Save',
        focus: controls.key,
        read: () => readField(controls, options, isTouched),
    });
}
