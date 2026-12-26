/** The colours classes get by themselves are told apart: `node --test tools/class_colours.test.mjs`. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { build } from 'esbuild';

const { outputFiles: [bundle] } = await build({
    entryPoints: ['visiofirm/static/ts/core/colour.ts'], bundle: true, format: 'esm', write: false,
});
const { defaultClassColour } = await import(`data:text/javascript,${encodeURIComponent(bundle.text)}`);

/** A colour in OKLab, where a distance is a difference seen. */
function oklab(hex) {
    const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255)
        .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    const l = Math.cbrt(0.4122 * r + 0.5363 * g + 0.0514 * b);
    const m = Math.cbrt(0.2119 * r + 0.6807 * g + 0.1074 * b);
    const s = Math.cbrt(0.0883 * r + 0.2817 * g + 0.63 * b);
    return [0.2105 * l + 0.7936 * m - 0.0041 * s, 1.978 * l - 2.4286 * m + 0.4506 * s, 0.0259 * l + 0.7828 * m - 0.8087 * s];
}

test('the first twenty class colours are unlike each other', () => {
    const colours = Array.from({ length: 20 }, (_, index) => defaultClassColour(index));
    for (const [i, one] of colours.entries()) {
        for (const other of colours.slice(0, i)) {
            const apart = Math.hypot(...oklab(one).map((value, axis) => value - oklab(other)[axis]));
            assert.ok(apart > 0.12, `${one} and ${other} are ${apart.toFixed(3)} apart`);
        }
    }
});

test('every class has a colour, past the list too', () => {
    for (const index of [20, 57, 400]) assert.match(defaultClassColour(index), /^#[0-9a-f]{6}$/);
});
