/** From what the browser recorded to a film for a page: the start and the waits cut out, smaller, with its captions and a picture. */
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { WORK } from './servers.mjs';

const LARGEST = 6e6; // bytes that a page can carry
const STAMP = /(\d+):(\d\d):(\d\d\.\d{3})/g;

const ffmpeg = (...args) => execFileSync('ffmpeg', ['-y', '-loglevel', 'error', ...args.map(String)]);
const lengthOf = (video) => Number(execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', video], { encoding: 'utf8' }));

/** When the green screen of the start is in the recording. */
function clapOf(video) {
    const rate = 25;
    const colours = execFileSync('ffmpeg', ['-loglevel', 'error', '-i', video, '-vf', `fps=${rate},scale=1:1:flags=area,format=rgb24`, '-f', 'rawvideo', '-'], { maxBuffer: 1e8 });
    for (let at = 0; at < colours.length; at += 3) {
        if (colours[at] < 60 && colours[at + 1] > 200 && colours[at + 2] < 60) return at / 3 / rate;
    }
    throw new Error(`${video} has no green screen to set its captions by`);
}

/** Where second `at` of the recording is in the film. */
export const moved = (at, cuts) => at - cuts.reduce((gone, [from, to]) => gone + Math.max(0, Math.min(at, to) - from), 0);

/** The captions of the film, from those of the recording; without one that is cut out whole. */
export function movedCaptions(captions, cuts) {
    const stamp = (at) => {
        const pad = (value) => String(Math.floor(value)).padStart(2, '0');
        return `${pad(at / 3600)}:${pad(at / 60 % 60)}:${(at % 60).toFixed(3).padStart(6, '0')}`;
    };
    return captions.replace(STAMP, (_, hours, minutes, rest) => stamp(moved(hours * 3600 + minutes * 60 + Number(rest), cuts)));
}

/** `cuts` are the stretches that go, in order. They, the captions, `poster` and `clapped` are in seconds since the chapter started. */
export function encode(id, { cuts, poster, clapped, pictures }, raw, out) {
    const work = join(WORK, 'cut');
    rmSync(work, { recursive: true, force: true });
    mkdirSync(work, { recursive: true });
    const name = `${id}.webm`;
    const source = join(raw, name);
    const late = clapped - clapOf(source);
    const gone = cuts.map(([from, to]) => `between(t,${(from - late).toFixed(3)},${(to - late).toFixed(3)})`).join('+');
    ffmpeg('-i', source, '-vf', `fps=25,select='not(${gone})',setpts=N/25/TB`, '-c:v', 'libvpx-vp9', '-lossless', 1, '-deadline', 'realtime', '-cpu-used', 8, '-row-mt', 1, '-an', join(work, name));
    writeFileSync(join(work, `${id}.vtt`), movedCaptions(readFileSync(join(raw, `${id}.vtt`), 'utf8'), cuts));
    execFileSync(join(import.meta.dirname, 'encode.sh'), [work, out], { stdio: ['ignore', 'ignore', 'pipe'] });
    const film = join(out, name);
    ffmpeg('-ss', poster - late, '-i', source, '-frames:v', 1, '-vf', 'scale=960:-2:out_range=full,format=yuvj420p', '-q:v', 3, join(out, `${id}.jpg`));
    if (statSync(film).size > LARGEST) { // a turning point cloud changes every pixel: the same with less detail
        renameSync(film, join(work, name));
        ffmpeg('-i', join(work, name), '-c:v', 'libvpx-vp9', '-crf', 42, '-b:v', 0, '-row-mt', 1, '-an', film);
    }
    rmSync(work, { recursive: true, force: true });
    const { size } = statSync(film);
    if (size > LARGEST) throw new Error(`${name} is too large for a page: ${(size / 1e6).toFixed(1)} MB`);
    return { seconds: Math.round(lengthOf(film)), bytes: size, pictures: [...pictures].sort() };
}
