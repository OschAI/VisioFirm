/** Colour strings as the canvas, the style settings and the class chips use them. */

export interface Rgb {
    r: number;
    g: number;
    b: number;
}

/** ``#rrggbb`` from ``#rgb``, ``#rrggbb`` or ``#rrggbbaa``; ``fallback`` for anything else. */
export function normalizeHex(color: unknown, fallback = '#22c55e'): string {
    if (typeof color !== 'string') return fallback;
    const hex = color.trim();
    if (/^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/.test(hex)) return hex.slice(0, 7);
    if (/^#[0-9a-fA-F]{3}$/.test(hex)) return `#${hex[1]}${hex[1]}${hex[2]}${hex[2]}${hex[3]}${hex[3]}`;
    return fallback;
}

export function hexToRgb(color: string, fallback = '#2563eb'): Rgb {
    const hex = normalizeHex(color, fallback);
    return {
        r: parseInt(hex.slice(1, 3), 16),
        g: parseInt(hex.slice(3, 5), 16),
        b: parseInt(hex.slice(5, 7), 16),
    };
}

export function hexToRgba(color: string, opacity: number): string {
    const { r, g, b } = hexToRgb(color);
    return `rgba(${r}, ${g}, ${b}, ${opacity})`;
}

/** ``#rrggbb`` for a hue in degrees and saturation and lightness in percent. */
export function hslToHex(hue: number, saturation: number, lightness: number): string {
    const s = saturation / 100;
    const l = lightness / 100;
    const a = s * Math.min(l, 1 - l);
    const channel = (n: number) => {
        const k = (n + hue / 30) % 12;
        const value = l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
        return Math.round(value * 255).toString(16).padStart(2, '0');
    };
    return `#${channel(0)}${channel(8)}${channel(4)}`;
}

/** Black or white, whichever contrasts more with a background colour (WCAG 2). */
export function inkOn(color: string): '#000' | '#fff' {
    const { r, g, b } = hexToRgb(color);
    const linear = (c: number): number => (c / 255 <= 0.03928 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4);
    const luminance = 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b);
    // Black's contrast, (L + 0.05) / 0.05, passes white's, 1.05 / (L + 0.05), above L = 0.179.
    return luminance > 0.179 ? '#000' : '#fff';
}

/** Each as unlike all those before it as can be, to the eye (OKLab): of hue, and of lightness. */
const CLASS_COLOURS = [
    '#22d356', '#0c0ce9', '#e90c64', '#679be9', '#22773c', '#a60ce9', '#e9900c', '#862a13', '#f65ae7', '#085a91',
    '#7a1386', '#1fd6d6', '#9e712e', '#5a5af6', '#2e9e93', '#d87995', '#c2c20a', '#7c9e2e', '#c20a9d', '#c22f0a',
] as const;

/** The colour a class gets until the project picks one; past the list, hues a golden angle apart. */
export function defaultClassColour(index: number): string {
    return CLASS_COLOURS[index] ?? hslToHex((index * 137.508) % 360, 72, 48);
}
