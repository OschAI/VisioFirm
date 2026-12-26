/**
 * Bundles the pages' scripts and styles from static/ts and static/css to static/dist.
 *
 *     node tools/build.mjs [--watch] [--inspect <folder>]
 *
 * One script per page, from static/ts/pages, with what pages share in chunks, and
 * one file per style sheet. Names carry a hash of the content, so a browser keeps
 * a file for good; manifest.json says which file an entry is now, for `script()`
 * and `style()` of the templates (visiofirm/assets.py). The output is committed,
 * so that an install needs no Node, and is the same on every system: CI compares
 * it. The libraries come from npm, at the versions of package.json; LICENSES.txt
 * has their licences.
 *
 * `--watch` builds again after each change; reload the page, but restart the
 * server when an entry is new. `--inspect` writes to a folder of its own a build
 * in which the browser suites can import the modules listed below: they are
 * entries too, so the page's own instances.
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { basename, join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { build, context } from 'esbuild';

const ROOT = resolve(import.meta.dirname, '..');
const STATIC = 'visiofirm/static';

const SCRIPTS = [
    'everyPage', 'signedIn', 'signedInAgain', 'login', 'dashboard', 'projectNew', 'projectSettings', 'projectAnalytics', 'projectRuns',
    'imageEditor', 'videoEditor', 'workspaces', 'security', 'settingsPreferences', 'settingsShortcuts',
    'assistantSettings', 'adminConsole',
];
const STYLES = ['base', 'tour', 'assistant', 'auth', 'setup', 'image_editor', 'video', 'settings', 'new_project', 'admin'];
/** What the browser suites and the tutorials look into, as /dev/js/<path>.js of their servers, besides the editors below. */
const INSPECTED = [
    'core/annotypes/obbHandles', 'core/api', 'core/errorReporter', 'core/keys', 'scene3d/pointCloudView', 'ui/colourPicker', 'ui/dateRange', 'ui/dialog', 'ui/fields/form', 'ui/fileDrop',
    'ui/keyboard/actions', 'ui/saveChip', 'ui/select', 'ui/stepper', 'ui/tooltip', 'ui/tray',
];
/** The image editor and the video editor, as the suites see them. */
const EDITORS = ['tests/e2e/editor.ts', 'tests/e2e/video.ts'];

const { values: { watch, inspect } } = parseArgs({ options: { watch: { type: 'boolean' }, inspect: { type: 'string' } } });
const OUT = inspect ? resolve(inspect) : join(ROOT, STATIC, 'dist');

/** Build options. A watched entry keeps its name, as the server reads the manifest once. */
const options = {
    absWorkingDir: ROOT,
    // A linked node_modules keeps its name, or its place on this machine would be in what is written.
    preserveSymlinks: true,
    bundle: true,
    format: 'esm',
    target: 'es2022',
    outdir: join(STATIC, 'dist'),
    entryNames: watch ? '[name]' : '[name]-[hash]',
    // A part that loads later has the name of its module, what pages share is a "chunk".
    chunkNames: '[name]-[hash]',
    assetNames: '[name]-[hash]',
    // Names stay whole: a stack trace then says which function failed, for a sixth more to download.
    minifySyntax: true,
    minifyWhitespace: true,
    metafile: true,
    write: false,
    logLevel: 'warning',
};
const scripts = {
    ...options,
    entryPoints: [
        ...SCRIPTS.map((name) => `${STATIC}/ts/pages/${name}.ts`),
        ...(inspect ? [...INSPECTED.map((name) => `${STATIC}/ts/${name}.ts`), ...EDITORS, 'node_modules/three/build/three.module.js'] : []),
    ],
    splitting: true,
    // For the incident page; a browser asks for one only when its developer tools are open.
    sourcemap: true,
    sourcesContent: false,
};
const styles = {
    ...options,
    entryPoints: STYLES.map((name) => `${STATIC}/css/${name}.css`),
    loader: { '.woff2': 'file' },
    // Font Awesome names .ttf files too, for browsers older than ours: they were never shipped.
    external: ['/static/*', '*.ttf'],
};

/** The name a template or a suite gives an entry: a page's own, or its path under static/ts or static/css. */
const nameOf = (source) => source.replace(/^(visiofirm\/static\/(ts\/pages|ts|css)|node_modules\/three\/build|tests\/e2e)\//, '').replace(/\.\w+$/, '');

/** The chunks a script imports at once, however deep, so that a page asks for all of them together. */
function chunksOf(outputs, file, found = new Set()) {
    for (const { path, kind, external } of outputs[file].imports) {
        if (kind !== 'import-statement' || external || found.has(path)) continue;
        found.add(path);
        chunksOf(outputs, path, found);
    }
    return found;
}

function manifestOf({ outputs }, part, wanted) {
    // The parts a page loads later are entries to esbuild as well, and have no name here.
    const entries = Object.entries(outputs).filter(([, { entryPoint }]) => wanted.includes(entryPoint))
        .map(([file, { entryPoint }]) => [nameOf(entryPoint), {
            file: basename(file),
            // Watched, a chunk's name is soon another: the browser finds them itself.
            ...(part === 'scripts' && { chunks: watch ? [] : [...chunksOf(outputs, file)].map((chunk) => basename(chunk)).sort() }),
        }]);
    return { [part]: Object.fromEntries(entries.sort(([a], [b]) => (a < b ? -1 : 1))) };
}

/** What others wrote in the files we ship: in the bundles, beside them, and in the Python package. */
function licences(...metafiles) {
    const inputs = metafiles.flatMap(({ inputs }) => Object.keys(inputs));
    const packages = inputs.map((file) => /^node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(file)?.[1]).filter(Boolean);
    const others = [...['fontawesome', 'inter', 'swagger-ui'].map((name) => [name, `${STATIC}/vendor/${name}`]),
        ['MoGe-2, with DINOv2 (see visiofirm/inference/moge/VENDOR.md)', 'visiofirm/inference/moge/vendor']];
    return [...[...new Set(packages)].sort().map((name) => {
        const { version } = JSON.parse(readFileSync(join(ROOT, 'node_modules', name, 'package.json'), 'utf8'));
        return [`${name} ${version}`, `node_modules/${name}`];
    }), ...others].map(([title, folder]) => {
        const file = ['LICENSE', 'license', 'LICENSE.md', 'LICENSE.txt'].map((name) => join(ROOT, folder, name)).find(existsSync);
        if (!file) throw new Error(`${title} has no licence file in ${folder}`);
        return `${'='.repeat(78)}\n${title}\n${'='.repeat(78)}\n\n${readFileSync(file, 'utf8').replaceAll('\r\n', '\n').trim()}\n`;
    }).join('\n');
}

function write([js, css]) {
    mkdirSync(OUT, { recursive: true });
    for (const old of readdirSync(OUT)) rmSync(join(OUT, old), { recursive: true });
    for (const { path, contents } of [...js.outputFiles, ...css.outputFiles]) writeFileSync(join(OUT, basename(path)), contents);
    const manifest = { ...manifestOf(js.metafile, 'scripts', scripts.entryPoints), ...manifestOf(css.metafile, 'styles', styles.entryPoints) };
    writeFileSync(join(OUT, 'LICENSES.txt'), licences(js.metafile, css.metafile));
    writeFileSync(join(OUT, 'manifest.json'), `${JSON.stringify(manifest, null, 1)}\n`);
}

if (!watch) {
    write(await Promise.all([scripts, styles].map(build)));
} else {
    const last = [];
    const watched = (part, index) => context({
        ...part,
        plugins: [{
            name: 'write',
            setup: ({ onEnd }) => onEnd((result) => {
                if (result.errors.length) return;
                last[index] = result;
                if (!last[0] || !last[1]) return;
                write(last);
                console.log(`${new Date().toLocaleTimeString()} built`);
            }),
        }],
    });
    for (const part of await Promise.all([scripts, styles].map(watched))) await part.watch();
}
