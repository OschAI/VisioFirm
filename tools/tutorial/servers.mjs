/** Starts and stops the servers that are filmed: one a chapter, freshly seeded, in a throwaway folder. */
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { delimiter, join, resolve } from 'node:path';
import { VERSION } from './hidden.mjs';

export const ROOT = resolve(import.meta.dirname, '../..');
const VENV = join(ROOT, '.venv/bin/python');
export const PYTHON = process.env.PYTHON ?? (existsSync(VENV) ? VENV : 'python');
/** Photographs, a clip and models are kept here for the next time. */
export const WORK = resolve(process.env.VF_WORK ?? join(tmpdir(), 'visiofirm-films'));
const WEIGHTS = resolve(process.env.VF_WEIGHTS ?? join(WORK, 'weights'));
const START_LIMIT = 300_000; // the first start fetches the pictures

const running = new Set();
process.on('exit', () => running.forEach((server) => {
    server.child.kill('SIGKILL');
    rmSync(server.home, { recursive: true, force: true });
}));
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(signal, () => process.exit(130));

/** The environment of a server, and of the command line that a film shows. */
export function environment(home) {
    const said = join(home, 'version');
    const metadata = join(said, `visiofirm-${VERSION}.dist-info`);
    mkdirSync(metadata, { recursive: true });
    writeFileSync(join(metadata, 'METADATA'), `Metadata-Version: 2.1\nName: visiofirm\nVersion: ${VERSION}\n`);
    return { ...process.env, PYTHONPATH: [said, ROOT, process.env.PYTHONPATH].filter(Boolean).join(delimiter) };
}

let build = null;
/** A build whose modules a chapter can reach: where the editor draws a picture, and what is on it. */
function inspected() {
    if (!build) {
        build = mkdtempSync(join(tmpdir(), 'visiofirm-film-build-'));
        process.on('exit', () => rmSync(build, { recursive: true, force: true }));
        execFileSync(process.execPath, ['tools/build.mjs', '--inspect', build], { cwd: ROOT, stdio: ['ignore', 'ignore', 'inherit'] });
    }
    return build;
}

const freePort = () => new Promise((done) => {
    const probe = createServer().listen(0, '127.0.0.1', () => {
        const { port } = probe.address();
        probe.close(() => done(port));
    });
});

/** A server with these projects; `seed` is what tools/tutorial/serve.py says of it. */
export async function start(projects) {
    const dist = inspected();
    const home = mkdtempSync(join(tmpdir(), 'visiofirm-film-'));
    const cache = join(home, 'cache');
    mkdirSync(cache);
    mkdirSync(WEIGHTS, { recursive: true });
    symlinkSync(WEIGHTS, join(cache, 'weights')); // models are large, and the same every time
    const env = {
        ...environment(home), FILM_PORT: String(await freePort()), FILM_DIST: dist, VISIOFIRM_CACHE_DIR: cache, VISIOFIRM_MCP_HOME: join(home, 'agents'),
    };
    const child = spawn(PYTHON, ['-m', 'tools.tutorial.serve', '--pictures', join(WORK, 'pictures'), '--projects', ...projects], { cwd: ROOT, env });
    const server = { child, home, output: '' };
    running.add(server);
    for (const stream of [child.stdout, child.stderr]) stream.on('data', (data) => { server.output += data; });
    server.ended = new Promise((done) => { child.on('close', done); }).then(() => running.delete(server));
    const ready = new Promise((done) => { child.stdout.on('data', () => /^READY$/m.test(server.output) && done(true)); });
    const late = new Promise((done) => { setTimeout(done, START_LIMIT, false).unref(); });
    if (await Promise.race([ready, server.ended.then(() => false), late]) !== true) {
        await stop(server);
        throw new Error(`The server did not start:\n${server.output}`);
    }
    server.seed = { ...JSON.parse(server.output.match(/^SEED (.*)$/m)[1]), home };
    return server;
}

export async function stop(server) {
    server.child.kill('SIGKILL');
    await server.ended;
    rmSync(server.home, { recursive: true, force: true });
}
