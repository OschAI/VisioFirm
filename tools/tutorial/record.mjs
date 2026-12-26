/**
 * Make the films of the documentation, or play them without a camera.
 *
 *     node tools/tutorial/record.mjs <folder> [chapter ...]
 *     node tools/tutorial/record.mjs --dry [chapter ...]
 *
 * Without names it takes all of them. <folder> gets a .webm, a .jpg and a .vtt
 * a chapter, index.json, which lists them, and CREDITS.md, which says whose
 * pictures they show. Each chapter has a server of its own, in a throwaway
 * folder. One whose page does not do what it shows fails, and the exit code is
 * 1; what was recorded before stays. README.md says what has to be installed.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { chromium } from 'playwright';
import chapters from './chapters/index.mjs';
import { setPace } from './cinema.mjs';
import { credits } from './credits.mjs';
import { encode } from './encode.mjs';
import { film } from './film.mjs';
import { WORK, start, stop } from './servers.mjs';

// 3D is drawn with the graphics card on a Mac, with the processor elsewhere.
const GRAPHICS = process.platform === 'darwin' ? ['--use-angle=metal'] : ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'];

const [folder, ...names] = process.argv.slice(2);
const dry = folder === '--dry';
const unknown = names.filter((name) => !chapters.some(({ id }) => id === name));
if (!folder || unknown.length) {
    const wrong = unknown.length ? `No such chapter: ${unknown.join(', ')}\n` : '';
    console.error(`usage: node tools/tutorial/record.mjs <folder>|--dry [chapter ...]\n${wrong}Chapters: ${chapters.map(({ id }) => id).join(', ')}`);
    process.exit(2);
}
if (dry) setPace(0);
const OUT = dry ? null : resolve(folder);
const RAW = join(WORK, 'raw');
for (const path of [RAW, OUT].filter(Boolean)) mkdirSync(path, { recursive: true });

/** Write a film into index.json, in the order of the chapters, and the credits of all of them. */
function list(chapter, made) {
    const index = join(OUT, 'index.json');
    const listed = new Map(existsSync(index) ? JSON.parse(readFileSync(index, 'utf8')).videos.map((one) => [one.id, one]) : []);
    const { id, title, description } = chapter;
    listed.set(id, { id, title, description, ...made, video: `${id}.webm`, poster: `${id}.jpg`, captions: `${id}.vtt`, recorded: new Date().toISOString().slice(0, 10) });
    const videos = chapters.flatMap((one) => listed.get(one.id) ?? []);
    writeFileSync(index, `${JSON.stringify({ captions_language: 'en', videos }, null, 2)}\n`);
    writeFileSync(join(OUT, 'CREDITS.md'), credits(videos));
}

const browser = await chromium.launch({ args: [...GRAPHICS, '--font-render-hinting=none'] });
let failed = 0;
for (const chapter of chapters.filter(({ id }) => !names.length || names.includes(id))) {
    const began = Date.now();
    let server = null;
    try {
        server = await start(chapter.projects);
        const shot = await film(browser, chapter, server.seed, RAW, dry);
        if (dry) console.log(`  played  ${chapter.id.padEnd(14)} ${((Date.now() - began) / 1000).toFixed(0).padStart(3)} s`);
        else {
            const made = encode(chapter.id, shot, RAW, OUT);
            list(chapter, made);
            console.log(`  made    ${chapter.id.padEnd(14)} ${String(made.seconds).padStart(3)} s  ${(made.bytes / 1e6).toFixed(1)} MB`);
        }
    } catch (error) {
        failed++;
        const log = server?.output.split('\n').filter((line) => /ERROR|Traceback|^\w*Error/.test(line)).slice(-5) ?? [];
        console.log(`  FAILED  ${chapter.id}\n${[String(error.stack ?? error).replace(/^\s+at (?!.*chapters).*\n?/gm, ''), ...log].join('\n').replace(/^/gm, '        | ')}`);
    }
    if (server) await stop(server);
}
await browser.close();
process.exit(failed ? 1 : 0);
