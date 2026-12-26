/** Starts the seeded servers of the browser suites and of perf.mjs, and stops them with the program. */
import { execFileSync, spawn } from 'node:child_process';
import { closeSync, existsSync, mkdirSync, mkdtempSync, openSync, readFileSync, symlinkSync } from 'node:fs';
import { connect } from 'node:net';
import { join, resolve } from 'node:path';
import { eventually } from './waits.mjs';

const ROOT = resolve(import.meta.dirname, '../..');
const VENV = join(ROOT, '.venv/bin/python');
const PYTHON = process.env.PYTHON ?? (existsSync(VENV) ? VENV : 'python');
const START_LIMIT = 180_000;

export const running = new Set();
/** A program that is stopped with the runner, its output in `log`; `ended` says what went wrong, or null. */
export function start(command, args, env, log, limit = 0) {
    const output = openSync(log, 'w');
    // Killed outright: Playwright takes a SIGTERM and may go on.
    const child = spawn(command, args,
        { cwd: ROOT, env: { ...process.env, ...env }, stdio: ['ignore', output, output], timeout: limit, killSignal: 'SIGKILL', detached: true });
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

/** Kill a program and all it started: each is the head of a process group. */
function kill({ pid }) {
    try {
        process.kill(-pid, 'SIGKILL');
    } catch (error) {
        if (error.code !== 'ESRCH') throw error;
    }
}

export async function end(server) {
    if (!server) return;
    kill(server.child);
    await server.ended;
}

const taken = (port) => new Promise((done) => {
    const socket = connect(port, '127.0.0.1', () => {
        socket.destroy();
        done(true);
    });
    socket.on('error', () => done(false));
});

let inspected = null;
/** A build whose modules a suite can import, made once a run; none for a suite that imports none: it runs on what ships. */
function distOf(suite, parent) {
    if (!readFileSync(join(import.meta.dirname, `${suite}.mjs`), 'utf8').includes('/dev/js/')) return '';
    if (!inspected) {
        inspected = join(parent, 'dist');
        execFileSync(process.execPath, [join(ROOT, 'tools/build.mjs'), '--inspect', inspected], { stdio: 'inherit' });
    }
    return inspected;
}

/** Two free ports in a row, of the ten from `first`: a server that stops late, or another program, may still have the first. */
async function freePorts(first) {
    for (let port = first; port < first + 10; port += 2) {
        if (!await taken(port) && !await taken(port + 1)) return port;
    }
    throw new Error(`The ports ${first} to ${first + 9} are taken`);
}

/** A seeded server for `suite` on two of the ten ports from `first`, with a folder of its own in `parent`. */
export async function serve(suite, first, parent, weights, env = {}) {
    const port = await freePorts(first);
    const folder = mkdtempSync(join(parent, `${port}-${suite}-`));
    const cache = join(folder, 'cache');
    const log = join(folder, 'server.log');
    mkdirSync(cache);
    symlinkSync(weights, join(cache, 'weights'));
    const server = start(PYTHON, ['tests/e2e/serve.py'], {
        E2E_PORT: String(port), E2E_DIST: distOf(suite, parent), VISIOFIRM_CACHE_DIR: cache, TMPDIR: folder, ...env,
    }, log);
    const written = () => readFileSync(log, 'utf8');
    const isReady = () => /^READY /m.test(written());
    await eventually(() => isReady() || !running.has(server.child), Boolean, START_LIMIT);
    if (!isReady()) {
        await end(server);
        throw new Error(`The server did not start:\n${written()}`);
    }
    // A project the server could not seed fails its suites far from the cause.
    for (const line of written().match(/^.*(?:skipped|seed failed): .*$/gm) ?? []) console.log(`  !     ${line}`);
    return { ...server, suite, port, folder };
}

process.on('exit', () => running.forEach(kill));
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, () => process.exit(130));
