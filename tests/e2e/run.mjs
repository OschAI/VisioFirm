/**
 * Runs the browser suites, several at once, each on its own seeded server.
 *
 *     node tests/e2e/run.mjs [--shard 1/4] [suite | suite/session ...]
 *
 * The suites and their times are in suites.mjs. The work is shared out by time
 * between the shards, and the lanes take from it until none is left; a lane
 * starts a new server for each suite, so none finds what another left, and keeps
 * it for the suite's sessions. A failing suite's output is printed, the others
 * still run, and the exit code is 1. The servers' data and logs are kept only
 * then. The slowest sessions are named at the end.
 *
 * VF_LANES sets how many run at once, VF_WEIGHTS a folder that keeps the models
 * downloaded, PYTHON the interpreter with VisioFirm. The ports are E2E_PORT, 9000
 * by default, and the 99 after it: ten for each lane.
 */
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs';
import { availableParallelism, tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { end, running, serve, start } from './server.mjs';
import { SECONDS } from './suites.mjs';

const HERE = import.meta.dirname;
const LANES = Number(process.env.VF_LANES ?? Math.min(3, Math.ceil(availableParallelism() / 2)));
const FIRST_PORT = Number(process.env.E2E_PORT ?? 9000);
const SUITE_LIMIT = 300_000;
/** Not suites: this runner, what they share, and two measurements, scale.mjs and perf.mjs. */
const OTHERS = ['run', 'server', 'suites', 'keyboard-lib', 'edges-lib', 'feedback-lib', 'fields-lib', 'scene-lib', 'late-lib', 'settings-lib', 'shapes-lib', 'video-lib', 'two-videos-lib', 'page-checks', 'pixels', 'png', 'unzip', 'waits',
     'scale', 'perf'];

function stop(message) {
    console.error(message);
    process.exit(2);
}

/** Every suite, or session of one, that `wanted` names; all of them when it names none. */
function jobsFor(wanted) {
    const jobs = Object.entries(SECONDS).flatMap(([suite, time]) => (typeof time === 'number'
        ? [{ name: suite, suite, seconds: time }]
        : Object.entries(time).map(([session, seconds]) => ({ name: `${suite}/${session}`, suite, session, seconds }))));
    const unknown = wanted.filter((name) => !jobs.some((job) => name === job.name || name === job.suite));
    if (unknown.length) stop(`No such suite: ${unknown.join(', ')}. There are: ${Object.keys(SECONDS).join(', ')}`);
    return wanted.length ? jobs.filter((job) => wanted.includes(job.name) || wanted.includes(job.suite)) : jobs;
}

/** The jobs shared out between `count` shards: the longest first, each to the shard with the least to do. */
function plan(jobs, count) {
    const parts = Array.from({ length: count }, () => ({ seconds: 0, jobs: [] }));
    for (const job of jobs.toSorted((a, b) => b.seconds - a.seconds)) {
        const part = parts.reduce((least, other) => (other.seconds < least.seconds ? other : least));
        part.seconds += job.seconds;
        part.jobs.push(job);
    }
    return parts;
}

/** The suite each lane is at. */
const under = [];
/**
 * Take the next job of a lane out of `left`: one of the suite it is at, else of
 * the suite with the most to do, first of those that no other lane is at.
 */
function next(left, lane) {
    const suites = Map.groupBy(left, (job) => job.suite);
    const rank = (suite) => [suite === under[lane], !under.includes(suite), suites.get(suite).reduce((sum, job) => sum + job.seconds, 0)];
    const [suite] = [...suites.keys()].sort((a, b) => {
        const [of, other] = [rank(a), rank(b)];
        const at = of.findIndex((value, i) => value !== other[i]);
        return at < 0 ? 0 : other[at] - of[at];
    });
    under[lane] = suite;
    const job = suites.get(suite).reduce((longest, one) => (one.seconds > longest.seconds ? one : longest));
    left.splice(left.indexOf(job), 1);
    return job;
}

/** Run a job against `server`; its output and what went wrong when it failed. What it waited for in vain is said either way. */
async function run({ name, suite, session }, { port, folder }) {
    const log = join(folder, `${name.replace(/\W+/g, '-')}.log`);
    const wrong = await start(process.execPath, [join(HERE, `${suite}.mjs`)], {
        VF_BASE: `http://127.0.0.1:${port}`, VF_LLM: `http://127.0.0.1:${port + 1}/v1`, VF_SESSION: session ?? '',
    }, log, SUITE_LIMIT).ended;
    const output = readFileSync(log, 'utf8');
    if (!wrong) for (const said of output.match(/^  !  .*$/gm) ?? []) console.log(said);
    return wrong && `${output}\n${wrong}`;
}

const line = (word, seconds, name) => `  ${word}  ${String(seconds).padStart(4)} s  ${name}`;

/** Run jobs until none is left; those done, with the time each took and whether it failed. */
async function runLane(left, lane) {
    const done = [];
    let server = null;
    while (left.length) {
        const job = next(left, lane);
        const since = Date.now();
        let problem;
        try {
            if (job.suite !== server?.suite || !running.has(server.child)) {
                await end(server);
                server = null;
                server = await serve(job.suite, FIRST_PORT + 10 * lane, FOLDER, WEIGHTS);
            }
            problem = await run(job, server);
        } catch (error) {
            problem = error.message;
        }
        const seconds = Math.round((Date.now() - since) / 1000);
        done.push({ name: job.name, seconds, failed: problem !== null });
        console.log(line(problem === null ? 'PASS' : 'FAIL', seconds, job.name));
        if (problem !== null) console.log(problem.replace(/^/gm, '        | '));
    }
    await end(server);
    return done;
}

const { values, positionals } = parseArgs({ options: { shard: { type: 'string', default: '1/1' } }, allowPositionals: true });
const [, shard, shards] = (/^(\d+)\/(\d+)$/.exec(values.shard) ?? stop('--shard is i/n, such as 1/4')).map(Number);
if (shard < 1 || shard > shards) stop(`There is no shard ${values.shard}`);
const unlisted = readdirSync(HERE).filter((file) => file.endsWith('.mjs')).map((file) => basename(file, '.mjs'))
    .filter((name) => !(name in SECONDS) && !OTHERS.includes(name));
if (unlisted.length) stop(`Give these a time in suites.mjs: ${unlisted.join(', ')}`);
if (!Number.isInteger(LANES) || LANES < 1 || LANES > 10) stop('VF_LANES is 1 to 10');
const left = plan(jobsFor(positionals), shards)[shard - 1].jobs;
if (!left.length) stop(`Shard ${values.shard} of these has nothing to run`);

const FOLDER = mkdtempSync(join(tmpdir(), 'visiofirm-e2e-'));
const WEIGHTS = resolve(process.env.VF_WEIGHTS ?? join(FOLDER, 'weights'));
mkdirSync(WEIGHTS, { recursive: true });

const since = Date.now();
const done = (await Promise.all(Array.from({ length: LANES }, (_, lane) => runLane(left, lane)))).flat();
const failed = done.filter((job) => job.failed).map((job) => job.name);
console.log('\nthe slowest:');
for (const { seconds, name } of done.toSorted((a, b) => b.seconds - a.seconds).slice(0, 5)) console.log(line('    ', seconds, name));
console.log(`\nshard ${values.shard}: ${done.length - failed.length} of ${done.length} passed in ${Math.round((Date.now() - since) / 1000)} s`);
if (failed.length) console.log(`failed: ${failed.join(', ')}\nlogs: ${FOLDER}`);
else rmSync(FOLDER, { recursive: true, force: true });
process.exit(failed.length ? 1 : 0);
