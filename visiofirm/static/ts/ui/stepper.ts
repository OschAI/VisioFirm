/**
 * A number field without the browser's spinners: a text field that is a
 * WAI-ARIA spinbutton, with − and + beside it.
 *
 *     <label>Length <input type="text" inputmode="decimal" data-stepper min="0.05" step="0.05"></label>
 *
 * Arrow keys step (Shift: ten steps), Page keys step by ten, Home and End go
 * to the bounds, and dragging the label sideways scrubs. `min`, `max` and
 * `step` are read from the input's attributes, as on a number input, so code
 * that sets `input.max` keeps working. Every change fires `input`; a
 * finished one (a click, a key, leaving the field) also fires `change`.
 */
import { h, targetOf } from '../core/dom.js';

const SCRUB_PX = 4;
// Each stepper's refresh of its ARIA values and buttons, for values set from code.
const refreshers = new WeakMap<HTMLInputElement, () => void>();

/** Make every `input[data-stepper]` under `root` a stepper. */
export function initSteppers(root: ParentNode = document): void {
    root.querySelectorAll<HTMLInputElement>('input[data-stepper]').forEach(enhanceStepper);
}

const bound = (text: string): number | null => (text === '' || Number.isNaN(Number(text)) ? null : Number(text));

function decimals(step: number): number {
    const text = String(step);
    return text.includes('.') ? text.length - text.indexOf('.') - 1 : 0;
}

export function enhanceStepper(input: HTMLInputElement): void {
    if (refreshers.has(input)) return;
    const name = input.getAttribute('aria-label') ?? input.labels?.[0]?.textContent?.trim() ?? 'value';
    input.setAttribute('role', 'spinbutton');
    input.autocomplete = 'off';
    input.inputMode ||= 'decimal';
    const minus = h('button', { type: 'button', tabindex: '-1', 'aria-label': `Decrease ${name}` }, '−');
    const plus = h('button', { type: 'button', tabindex: '-1', 'aria-label': `Increase ${name}` }, '+');
    const wrap = h('span', { class: `vf-step ${input.dataset.stepper === 'sm' ? 'vf-step--sm' : ''}`.trim() });
    input.before(wrap);
    wrap.append(minus, input, plus);

    const step = (): number => bound(input.step) ?? 1;
    const min = (): number | null => bound(input.min);
    const max = (): number | null => bound(input.max);

    function clamp(value: number): number {
        const low = min();
        const high = max();
        const places = decimals(step());
        let out = Number(value.toFixed(places));
        if (low !== null) out = Math.max(low, out);
        if (high !== null) out = Math.min(high, out);
        return out;
    }

    function reflect(): void {
        const value = bound(input.value);
        const low = min();
        const high = max();
        if (value === null) input.removeAttribute('aria-valuenow');
        else input.setAttribute('aria-valuenow', String(value));
        if (low === null) input.removeAttribute('aria-valuemin');
        else input.setAttribute('aria-valuemin', String(low));
        if (high === null) input.removeAttribute('aria-valuemax');
        else input.setAttribute('aria-valuemax', String(high));
        minus.disabled = input.disabled || (value !== null && low !== null && value <= low);
        plus.disabled = input.disabled || (value !== null && high !== null && value >= high);
    }

    function set(value: number, done: boolean): void {
        const next = clamp(value);
        if (String(next) !== input.value) {
            input.value = String(next);
            input.dispatchEvent(new Event('input', { bubbles: true }));
        }
        reflect();
        if (done) input.dispatchEvent(new Event('change', { bubbles: true }));
    }

    const current = (): number => bound(input.value) ?? min() ?? 0;
    const nudge = (steps: number): void => set(current() + steps * step(), true);

    minus.addEventListener('click', (event) => nudge(event.shiftKey ? -10 : -1));
    plus.addEventListener('click', (event) => nudge(event.shiftKey ? 10 : 1));
    input.addEventListener('keydown', (event) => {
        const big = event.shiftKey ? 10 : 1;
        const moves: Record<string, () => void> = {
            ArrowUp: () => nudge(big),
            ArrowDown: () => nudge(-big),
            PageUp: () => nudge(10),
            PageDown: () => nudge(-10),
            Home: () => { const low = min(); if (low !== null) set(low, true); },
            End: () => { const high = max(); if (high !== null) set(high, true); },
        };
        const action = moves[event.key];
        if (!action) return;
        event.preventDefault();
        action();
    });
    // Typed text is only checked when the person is done with it.
    input.addEventListener('input', reflect);
    input.addEventListener('blur', () => {
        const typed = bound(input.value.replace(',', '.'));
        if (typed !== null && String(clamp(typed)) !== input.value) set(typed, true);
    });

    // Drag the label sideways to scrub; a click on it still focuses the field.
    const scrubber = input.labels?.[0];
    if (scrubber) {
        scrubber.classList.add('vf-step-scrub');
        scrubber.addEventListener('pointerdown', (event) => {
            if (event.button !== 0 || wrap.contains(targetOf(event))) return;
            const startX = event.clientX;
            const start = current();
            let moved = false;
            scrubber.setPointerCapture(event.pointerId);
            const onMove = (move: PointerEvent): void => {
                const steps = Math.round((move.clientX - startX) / SCRUB_PX);
                if (!steps && !moved) return;
                moved = true;
                set(start + steps * step() * (move.shiftKey ? 10 : 1), false);
            };
            const onUp = (): void => {
                scrubber.removeEventListener('pointermove', onMove);
                if (moved) input.dispatchEvent(new Event('change', { bubbles: true }));
            };
            scrubber.addEventListener('pointermove', onMove);
            scrubber.addEventListener('pointerup', onUp, { once: true });
            scrubber.addEventListener('pointercancel', onUp, { once: true });
        });
    }
    refreshers.set(input, reflect);
    reflect();
}

/** Set a stepper from code: like an assignment, it fires no event. */
export function setStepper(input: HTMLInputElement, value: number | string): void {
    input.value = String(value);
    refreshers.get(input)?.();
}
