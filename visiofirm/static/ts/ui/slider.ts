/**
 * VisioFirm's slider: a native `<input type="range" class="vf-slider">`, so
 * keyboard, forms and screen readers work as usual, drawn by theme.css the
 * same way in every browser. Browsers have no portable "filled part" of a
 * range track, so this keeps `--vf-slider-fill` (0 to 1) on the input, and
 * writes the value, formatted, into the output beside it.
 */

/** How a slider shows its value, unit included. */
export type SliderFormat = (value: number) => string;

export const asPercent: SliderFormat = (value) => `${Math.round(value * 100)}%`;
export const asDecimal: SliderFormat = (value) => value.toFixed(2);
export const asPixels: SliderFormat = (value) => `${value} px`;

const refreshers = new WeakMap<HTMLInputElement, () => void>();

/** Make `input` follow its value as it moves: its filled track, and `output` when given. */
export function bindSlider(input: HTMLInputElement, output: Element | null = null,
                           format: SliderFormat = String): void {
    const refresh = (): void => {
        const min = Number(input.min || 0);
        const max = Number(input.max || 100);
        const value = Number(input.value);
        input.style.setProperty('--vf-slider-fill', String(max > min ? (value - min) / (max - min) : 0));
        if (output) output.textContent = format(value);
    };
    refreshers.set(input, refresh);
    input.addEventListener('input', refresh);
    refresh();
}

/** Set a bound slider from code: an assigned value fires no input event. */
export function setSlider(input: HTMLInputElement, value: number): void {
    input.value = String(value);
    refreshers.get(input)?.();
}
