/**
 * Names get into addresses in one way: `segment()` of core/api/paths.ts, and the
 * filter `segment` in the templates. Both refuse "." and "..", which a browser
 * folds away, so that a request for a class would reach its project.
 *
 *     node tools/check_addresses.mjs
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(fileURLToPath(new URL('.', import.meta.url)), '..');
const ONLY = 'visiofirm/static/ts/core/api/paths.ts';

/** What is wrong in a file, by its path from the root and its text. */
export function problems(path, text) {
    if (path === ONLY) return [];
    const wrong = path.endsWith('.ts')
        ? /\b(encodeURIComponent|encodeURI|escape)\s*\(|\bencodeURIComponent\b/
        : /(?:href|action|src|data-[\w-]*url)="\/(?:projects|annotation|orgs)\/\{\{(?![^}]*\|\s*segment\s*\}\})/;
    return text.split('\n').flatMap((line, i) => (wrong.test(line) ? [`${path}:${i + 1}: a name in an address goes through segment()`] : []));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
    const found = [['visiofirm/static/ts', '.ts'], ['visiofirm/templates', '.html']].flatMap(([folder, kind]) =>
        readdirSync(join(ROOT, folder), { recursive: true }).filter((name) => name.endsWith(kind))
            .flatMap((name) => problems(`${folder}/${name}`, readFileSync(join(ROOT, folder, name), 'utf8'))));
    if (found.length) {
        console.error(found.join('\n'));
        process.exit(1);
    }
    console.log('Addresses: every name goes through segment()');
}
