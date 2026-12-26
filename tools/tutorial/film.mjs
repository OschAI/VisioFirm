/** Plays one chapter: opens the page, lets the chapter act on it, and keeps what the browser recorded. */
import { mkdirSync, readdirSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { finishTracks } from './cinema.mjs';
import { HIDDEN, hide } from './hidden.mjs';
import { SIZE, Stage } from './stage.mjs';

/** Only the server that is filmed answers. */
async function ownWorld(context, base) {
    await context.route((url) => /^https?:$/.test(url.protocol) && url.port !== new URL(base).port, (route) => route.abort());
}

/** Film one chapter into `out`: the recording, its captions, and what to cut. Nothing is kept of a dry run. */
export async function film(browser, chapter, seed, out, dry) {
    const raw = join(out, `.${chapter.id}`);
    rmSync(raw, { recursive: true, force: true });
    mkdirSync(raw, { recursive: true });
    const context = await browser.newContext({
        viewport: SIZE, acceptDownloads: true, locale: 'en-GB', timezoneId: 'Europe/Paris', ...dry ? {} : { recordVideo: { dir: raw, size: SIZE } },
    });
    await context.addInitScript(hide, HIDDEN);
    const own = { ...seed, base: chapter.host ? seed.base.replace('127.0.0.1', chapter.host) : seed.base };
    await ownWorld(context, own.base);
    const page = await context.newPage();
    const stage = new Stage(page, own, chapter);
    let failure = null;
    try {
        await chapter.run(stage);
        await stage.end();
    } catch (error) {
        failure = error;
        await page.screenshot({ path: join(out, `${chapter.id}.failed.png`) }).catch(() => {});
    }
    const { captions } = finishTracks(page);
    await context.close();
    if (stage.problems.length) failure = new Error([failure?.stack, `Errors in the page: ${stage.problems.join(' | ')}`].filter(Boolean).join('\n'));
    if (!failure && !dry) {
        renameSync(join(raw, readdirSync(raw).find((name) => name.endsWith('.webm'))), join(out, `${chapter.id}.webm`));
        writeFileSync(join(out, `${chapter.id}.vtt`), captions);
    }
    rmSync(raw, { recursive: true, force: true });
    if (failure) throw failure;
    rmSync(join(out, `${chapter.id}.failed.png`), { force: true });
    return { cuts: [[0, stage.begins], ...stage.cuts], poster: stage.poster, clapped: stage.clapped, pictures: stage.pictures };
}
