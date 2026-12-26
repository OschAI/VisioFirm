/**
 * Attribute mode: Tab goes from object to object, the view follows, and
 * digits set its attributes, so a whole image is filled in from the keyboard.
 *
 * A digit is an attribute's hotkey, or the next digit free for one without. A
 * yes or no turns at once; a choice or a rating then asks for the digit of
 * its value; what is typed (a text, a number, a date) moves the focus to the
 * form, and Enter or Esc comes back. The bar over the canvas says all this,
 * and Esc leaves.
 *
 * Both editors have it: each says what its objects are and how one is
 * selected, shown and changed ({@link AttributeHost}).
 */
import { onShortcutsChange, type KeyLayer } from '../../ui/keyboard/actions.js';
import { h } from '../../core/dom.js';
import { attributeLabel, choicesOf, nextValue, withChoice } from '../../ui/fields/index.js';
import type { Annotation, AttributeDef } from '../../core/types.js';
import { keyCaps } from '../../ui/keyboard/keyCaps.js';

export interface AttributeHost {
    /** What the objects are on: the canvas's container, where the bar is shown. */
    stage: HTMLElement;
    /** The side panel with the object's form. */
    form: HTMLElement;
    objects(): Annotation[];
    /** What to do where there is none: "Open another image". */
    elsewhere: string;
    selected(): Annotation | null;
    /** Select it and bring it into view. */
    show(annotation: Annotation): void;
    name(annotation: Annotation): string;
    colour(annotation: Annotation): string;
    attributes(annotation: Annotation): Array<{ defn: AttributeDef; value: unknown }>;
    set(annotation: Annotation, key: string, value: unknown): void;
    /** Put the focus on one attribute of the form. */
    focus(key: string): void;
    /** Keep the view as it is now (on entering, and on each new image), and come back to it. */
    enter(): void;
    leave(): void;
}

/** "Yes", "red", "red, blue", or a dash: an attribute's value in the bar. */
function valueText(value: unknown): string {
    if (value === true) return 'Yes';
    if (value === false) return 'No';
    if (Array.isArray(value)) return value.length ? value.join(', ') : '\u2013';
    return value === undefined || value === null || value === '' ? '\u2013' : String(value);
}

/** Each attribute's digit: its own hotkey first, the free ones in order after. */
function digits(defs: readonly AttributeDef[]): Map<string, AttributeDef> {
    const out = new Map<string, AttributeDef>();
    const own = (defn: AttributeDef): string | null => /[1-9]$/.exec(defn.hotkey ?? '')?.[0] ?? null;
    for (const defn of defs) {
        const digit = own(defn);
        if (digit) out.set(digit, defn);
    }
    const free = Array.from({ length: 9 }, (_, index) => String(index + 1)).filter((digit) => !out.has(digit));
    for (const defn of defs) {
        if (own(defn)) continue;
        const digit = free.shift();
        if (digit) out.set(digit, defn);
    }
    return new Map([...out].sort(([a], [b]) => a.localeCompare(b)));
}

/** The page's mode. */
let ofPage: AttributeMode | null = null;

/** A value was set, from the side panel or by a key: the bar shows it. */
export const attributesChanged = (): void => ofPage?.render();

export class AttributeMode {
    private bar: HTMLElement | null = null;
    /** The attribute whose value the next digit picks. */
    private choosing: string | null = null;
    private readonly body = h('div', {});
    private readonly status = h('span', { class: 'vf-sr-only', role: 'status' });

    constructor(private readonly host: AttributeHost) {
        ofPage = this;
        onShortcutsChange(() => this.render());
        // Typing a value ends with Enter or Esc, and the keys are the mode's again.
        host.form.addEventListener('keydown', (event) => {
            if (!this.bar || event.defaultPrevented || (event.key !== 'Enter' && event.key !== 'Escape')) return;
            if (!(event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement)) return;
            event.preventDefault();
            event.stopPropagation();
            event.target.blur();
        });
    }

    get on(): boolean {
        return this.bar !== null;
    }

    toggle(): void {
        if (this.bar) this.leave();
        else this.enter();
    }

    private enter(): void {
        const objects = this.host.objects();
        if (!objects.length) return;
        this.host.enter();
        this.bar = h('div', { class: 'vf-attr-mode', role: 'region', 'aria-label': 'Attribute mode' }, this.body, this.status);
        this.host.stage.append(this.bar);
        this.host.stage.classList.add('is-attribute-mode');
        const selected = this.host.selected();
        this.show(selected && objects.includes(selected) ? selected : objects[0]);
    }

    leave(): void {
        if (!this.bar) return;
        this.bar.remove();
        this.bar = null;
        this.choosing = null;
        this.status.textContent = '';
        this.host.stage.classList.remove('is-attribute-mode');
        this.host.leave();
    }

    private show(annotation: Annotation): void {
        this.choosing = null;
        this.host.show(annotation);
        this.render();
    }

    private step(by: number): void {
        const objects = this.host.objects();
        if (!objects.length) return;
        const selected = this.host.selected();
        const at = selected ? objects.indexOf(selected) : -1;
        this.show(objects[at < 0 ? (by > 0 ? 0 : objects.length - 1) : (at + by + objects.length) % objects.length]);
    }

    /** Another image or frame is shown: go on with its first object, or with `preferred`. */
    restart(preferred?: Annotation): void {
        if (!this.bar) return;
        const first = preferred ?? this.host.objects()[0];
        this.host.enter();
        if (first) this.show(first);
        else this.render();
    }

    /** Another task is in hand: go on with its first object, unless one was picked. */
    changeTask(): void {
        if (this.bar && !this.host.selected()) this.step(1);
    }

    /** The canvas was resized, and shows the whole image again: go back to the object. */
    reframe(): void {
        const selected = this.host.selected();
        if (this.bar && selected) this.host.show(selected);
    }

    private pressed(digit: string): void {
        const selected = this.host.selected();
        // A prediction can be selected too: it is accepted first, then filled in.
        if (!selected || !this.host.objects().includes(selected)) return;
        const attributes = this.host.attributes(selected);
        const value = (defn: AttributeDef): unknown => attributes.find((entry) => entry.defn.key === defn.key)?.value;
        const open = attributes.find((entry) => entry.defn.key === this.choosing)?.defn;
        if (open) {
            const choice = choicesOf(open)[Number(digit) - 1];
            if (!choice) return;
            // A multi field keeps asking: several are often true.
            if (open.type !== 'multi') this.choosing = null;
            this.host.set(selected, open.key, withChoice(open, value(open), choice));
            this.render();
            return;
        }
        const defn = digits(attributes.map((entry) => entry.defn)).get(digit);
        if (!defn) return;
        if (defn.type === 'bool' || defn.type === 'boolean') this.host.set(selected, defn.key, nextValue(defn, value(defn)));
        else if (choicesOf(defn).length) this.choosing = defn.key;
        else this.host.focus(defn.key);
        this.render();
    }

    /** Tab, the digits and Esc, while the mode is on. */
    readonly keys: KeyLayer = (combo) => {
        if (!this.bar) return false;
        if (combo === 'tab') this.step(1);
        else if (combo === 'shift+tab') this.step(-1);
        else if (/^[1-9]$/.test(combo)) this.pressed(combo);
        else if (combo === 'esc' && this.choosing) {
            this.choosing = null;
            this.render();
        } else if (combo === 'esc') this.leave();
        else return false;
        return true;
    };

    /** Draw the bar again: an attribute, the selection or the objects changed. */
    render(): void {
        if (!this.bar) return;
        const objects = this.host.objects();
        const selected = this.host.selected();
        const at = selected ? objects.indexOf(selected) : -1;
        const attributes = selected && at >= 0 ? this.host.attributes(selected) : [];
        const open = attributes.find((entry) => entry.defn.key === this.choosing);
        if (!open) this.choosing = null;
        const name = selected && at >= 0 ? this.host.name(selected) : objects.length ? 'No object selected' : 'No objects here';
        const where = at >= 0 ? `${at + 1} of ${objects.length}` : '';

        const row = open
            ? [
                h('span', { class: 'vf-attr-mode__ask' }, attributeLabel(open.defn.key)),
                ...choicesOf(open.defn).map((choice, index) => this.chip(
                    String(index + 1), choice.label, '',
                    Array.isArray(open.value) ? open.value.includes(choice.value) : open.value === choice.value)),
                (open.defn.options?.length ?? 0) > 9
                    ? h('span', { class: 'vf-attr-mode__more' }, `+${(open.defn.options?.length ?? 0) - 9} in the panel`) : null,
            ]
            : attributes.length
                ? [...digits(attributes.map((entry) => entry.defn))].map(([digit, defn]) => {
                    const value = attributes.find((entry) => entry.defn === defn)?.value;
                    return this.chip(digit, attributeLabel(defn.key), valueText(value), value === true);
                })
                : [h('span', { class: 'vf-attr-mode__more' },
                    at >= 0 ? 'This class has no attributes.' : objects.length ? 'Press Tab to go to the first one.'
                        : `${this.host.elsewhere}, or leave the mode.`)];

        this.body.replaceChildren(
            h('div', { class: 'vf-attr-mode__head' },
                h('span', { class: 'vf-attr-mode__tag' },
                    h('i', { class: 'fas fa-list-check', 'aria-hidden': 'true' }), ' Attribute mode'),
                h('span', { class: 'ma-object__dot', 'aria-hidden': 'true', hidden: at < 0,
                    style: selected ? `background:${this.host.colour(selected)}` : '' }),
                h('strong', {}, name), h('span', { class: 'vf-attr-mode__where' }, where),
                h('span', { class: 'vf-attr-mode__keys' },
                    keyCaps('tab'), ' next ', keyCaps('shift+tab'), ' previous ', keyCaps('esc'), open ? ' back' : ' leave'),
                h('button', {
                    type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': 'Leave attribute mode',
                    onclick: () => this.leave(),
                }, h('i', { class: 'fas fa-xmark', 'aria-hidden': 'true' }))),
            h('div', { class: 'vf-attr-mode__row' }, ...row));
        const said = [name, where, ...attributes.map(({ defn, value }) => `${attributeLabel(defn.key)} ${valueText(value)}`)].join(', ');
        if (said !== this.status.textContent) this.status.textContent = said;
    }

    /** A digit with what it sets; a click does the same. */
    private chip(digit: string, label: string, value: string, active: boolean): HTMLElement {
        return h('button', {
            type: 'button', class: `vf-attr-mode__chip${active ? ' is-active' : ''}`, 'aria-pressed': String(active),
            // The press keeps the focus where it was: the keys go on working.
            onpointerdown: (event) => event.preventDefault(),
            onclick: () => this.pressed(digit),
        }, keyCaps(digit), label, value ? h('b', {}, value) : null);
    }
}
