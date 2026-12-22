/**
 * Runs the browser suites, several at once, each on its own seeded server.
 *
 *     node tests/e2e/run.mjs [--shard 1/4] [suite | suite/session ...]
 *
 * The suites and their times are in suites.mjs. The work is shared out by time
 * between the shards, then the lanes; a lane starts a new server for each suite,
 * so none finds what another left, and keeps it for the suite's sessions. A
 * failing suite's output is printed, the others still run, and the exit code
 * is 1. The servers' data and logs are kept only then.
 *
 * VF_LANES sets how many run at once, VF_WEIGHTS a folder that keeps the models
 * downloaded, PYTHON the interpreter with VisioFirm. The ports are 9000 to 9098.
 */
import { spawn } from 'node:child_process';
import { closeSync, existsSync, mkdirSync, mkdtempSync, openSync, readFileSync, readdirSync, rmSync, symlinkSync } from 'node:fs';
import { connect } from 'node:net';
import { availableParallelism, tmpdir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';
import { parseArgs } from 'node:util';
import { SECONDS } from './suites.mjs';

const HERE = import.meta.dirname;
const ROOT = resolve(HERE, '../..');
const VENV = join(ROOT, '.venv/bin/python');
const PYTHON = process.env.PYTHON ?? (existsSync(VENV) ? VENV : 'python');
const LANES = Number(process.env.VF_LANES ?? Math.min(3, Math.ceil(availableParallelism() / 2)));
const FIRST_PORT = 9000;
const START_LIMIT = 180_000;
const SUITE_LIMIT = 300_000;
/** Not suites: this runner, what they share, and scale.mjs, a measurement made by hand on data of its own. */
const OTHERS = ['run', 'suites', 'keyboard-lib', 'page-checks', 'pixels', 'scale'];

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

/** The jobs shared out in `count` parts, shards or lanes: the longest first, each to the part with the least to do. */
function plan(jobs, count) {
    const parts = Array.from({ length: count }, () => ({ seconds: 0, jobs: [] }));
    for (const job of jobs.toSorted((a, b) => b.seconds - a.seconds)) {
        const part = parts.reduce((least, other) => (other.seconds < least.seconds ? other : least));
        part.seconds += job.seconds;
        part.jobs.push(job);
    }
    // The sessions of a suite one after another, on one server.
    for (const part of parts) part.jobs.sort((a, b) => a.name.localeCompare(b.name));
    return parts;
}

const running = new Set();
/** A program that is stopped with the runner, its output in `log`; `ended` says what went wrong, or null. */
function start(command, args, env, log, limit = 0) {
    const output = openSync(log, 'w');
    // Killed outright: Playwright takes a SIGTERM and may go on.
    const child = spawn(command, args,
        { cwd: ROOT, env: { ...process.env, ...env }, stdio: ['ignore', output, output], timeout: limit, killSignal: 'SIGKILL' });
    closeSync(output);
    running.add(child);
    const ended = new Promise((done) => {
        child.on('error', (error) => done(error.message));
        child.on('exit', (code, signal) => {
            if (limit && child.killed) done(`timed out after ${limit / 1000} s`);
            else done(code === 0 ? null : `ended with ${signal ?? `exit code ${code}`}`);
        });
    }).finally(() => running.delete(child));
    return { child, ended };
}

async function end(server) {
    server?.child.kill('SIGKILL');
    await server?.ended;
}

const taken = (port) => new Promise((done) => {
    const socket = connect(port, '127.0.0.1', () => {
        socket.destroy();
        done(true);
    });
    socket.on('error', () => done(false));
});

/** A seeded server for `suite`, with a folder of its own. */
async function serve(suite, port) {
    for (const wanted of [port, port + 1]) if (await taken(wanted)) throw new Error(`Port ${wanted} is taken`);
    const folder = mkdtempSync(join(FOLDER, `${port}-${suite}-`));
    const cache = join(folder, 'cache');
    const log = join(folder, 'server.log');
    mkdirSync(cache);
    symlinkSync(WEIGHTS, join(cache, 'weights'));
    const server = start(PYTHON, ['tests/e2e/serve.py'], { E2E_PORT: String(port), VISIOFIRM_CACHE_DIR: cache, TMPDIR: folder }, log);
    const written = () => readFileSync(log, 'utf8');
    for (const since = Date.now(); !/^READY /m.test(written());) {
        if (!running.has(server.child) || Date.now() - since > START_LIMIT) {
            await end(server);
            throw new Error(`The server did not start:\n${written()}`);
        }
        await pause(200);
    }
    // A project the server could not seed fails its suites far from the cause.
    for (const line of written().match(/^.*(?:skipped|seed failed): .*$/gm) ?? []) console.log(`  !     ${line}`);
    return { ...server, suite, port, folder };
}

/** Run a job against `server`; its output and what went wrong when it failed. */
async function run({ name, suite, session }, { port, folder }) {
    const log = join(folder, `${name.replace(/\W+/g, '-')}.log`);
    const wrong = await start(process.execPath, [join(HERE, `${suite}.mjs`)], {
        VF_BASE: `http://127.0.0.1:${port}`, VF_LLM: `http://127.0.0.1:${port + 1}/v1`, VF_SESSION: session ?? '',
    }, log, SUITE_LIMIT).ended;
    return wrong && `${readFileSync(log, 'utf8')}\n${wrong}`;
}

/** Run a lane's jobs in turn; the names of those that failed. */
async function runLane({ jobs }, port) {
    const failed = [];
    let server = null;
    for (const job of jobs) {
        const since = Date.now();
        let problem;
        try {
            if (job.suite !== server?.suite || !running.has(server.child)) {
                await end(server);
                server = null;
                server = await serve(job.suite, port);
            }
            problem = await run(job, server);
        } catch (error) {
            problem = error.message;
        }
        console.log(`${problem === null ? '  PASS ' : '  FAIL '} ${String(Math.round((Date.now() - since) / 1000)).padStart(4)} s  ${job.name}`);
        if (problem === null) continue;
        failed.push(job.name);
        console.log(problem.replace(/^/gm, '        | '));
    }
    await end(server);
    return failed;
}

const { values, positionals } = parseArgs({ options: { shard: { type: 'string', default: '1/1' } }, allowPositionals: true });
const [, shard, shards] = (/^(\d+)\/(\d+)$/.exec(values.shard) ?? stop('--shard is i/n, such as 1/4')).map(Number);
if (shard < 1 || shard > shards) stop(`There is no shard ${values.shard}`);
const unlisted = readdirSync(HERE).filter((file) => file.endsWith('.mjs')).map((file) => basename(file, '.mjs'))
    .filter((name) => !(name in SECONDS) && !OTHERS.includes(name));
if (unlisted.length) stop(`Give these a time in suites.mjs: ${unlisted.join(', ')}`);
if (!Number.isInteger(LANES) || LANES < 1 || LANES > 10) stop('VF_LANES is 1 to 10');
// The shards first: their machines may not all have the same number of lanes.
const lanes = plan(plan(jobsFor(positionals), shards)[shard - 1].jobs, LANES);

const FOLDER = mkdtempSync(join(tmpdir(), 'visiofirm-e2e-'));
const WEIGHTS = resolve(process.env.VF_WEIGHTS ?? join(FOLDER, 'weights'));
mkdirSync(WEIGHTS, { recursive: true });
process.on('exit', () => running.forEach((child) => child.kill('SIGKILL')));
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, () => process.exit(130));

const since = Date.now();
const failed = (await Promise.all(lanes.map((lane, i) => runLane(lane, FIRST_PORT + 10 * i)))).flat();
const count = lanes.reduce((sum, lane) => sum + lane.jobs.length, 0);
console.log(`\nshard ${values.shard}: ${count - failed.length} of ${count} passed in ${Math.round((Date.now() - since) / 1000)} s`);
if (failed.length) console.log(`failed: ${failed.join(', ')}\nlogs: ${FOLDER}`);
else rmSync(FOLDER, { recursive: true, force: true });
process.exit(failed.length ? 1 : 0);
