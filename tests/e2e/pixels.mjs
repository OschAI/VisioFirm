/**
 * What a 3D view shows: when it is at rest, and the pixels of its screenshots,
 * compared inside the page: handed to Node one number at a time, a picture of
 * the view takes seconds.
 */

/** Count how often the pages opened from now on draw in 3D, in `window.draws`. */
export const countDraws = (page) => page.addInitScript(() => {
    window.draws = 0;
    const draw = WebGL2RenderingContext.prototype.drawArrays;
    WebGL2RenderingContext.prototype.drawArrays = function (...args) {
        window.draws++;
        return draw.apply(this, args);
    };
});

/** Wait until ten frames in a row have drawn nothing; `countDraws` came first. */
export async function atRest(page) {
    await page.evaluate(() => { window.rest = { draws: -1, frames: 0 }; });
    await page.waitForFunction(() => {
        const { rest, draws } = window;
        rest.frames = rest.draws === draws ? rest.frames + 1 : 0;
        rest.draws = draws;
        return rest.frames >= 10;
    }, null, { polling: 'raf', timeout: 120_000 });
}

/** A picture, as base64, of a part of the page with a 3D view in it: a busy machine without a GPU takes long to draw one. */
export const pictureOf = async (page, clip) => (await page.screenshot({ clip, timeout: 120_000 })).toString('base64');

/** How many pixels of the base64 PNGs `shots` are `kind`, and what share of all that is. */
const count = (page, kind, shots) => page.evaluate(async ([wanted, images]) => {
    const [a, b] = await Promise.all(images.map(async (data) => {
        const img = new Image();
        img.src = `data:image/png;base64,${data}`;
        await img.decode();
        const g = new OffscreenCanvas(img.width, img.height).getContext('2d');
        g.drawImage(img, 0, 0);
        return g.getImageData(0, 0, img.width, img.height).data;
    }));
    const is = {
        lit: (i) => a[i] + a[i + 1] + a[i + 2] > 300,
        red: (i) => a[i] > 220 && a[i + 1] < 40 && a[i + 2] < 40,
        blue: (i) => a[i + 2] > 220 && a[i] < 40 && a[i + 1] < 40,
        changed: (i) => Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]) > 30,
    }[wanted];
    let found = 0;
    for (let i = 0; i < a.length; i += 4) if (is(i)) found++;
    return { found, share: found / (a.length / 4) };
}, [kind, shots]);

export const lit = async (page, shot) => (await count(page, 'lit', [shot])).share;
/** WebGL frames are not bit-identical even at rest, so a camera move is a large share, not any change. */
export const changed = async (page, before, after) => (await count(page, 'changed', [before, after])).share;
export const coloured = async (page, colour, shot) => (await count(page, colour, [shot])).found;
