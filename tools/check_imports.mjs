/**
 * Imports between the front end's folders go one way: pages, then features, then ui, then core.
 *
 *     node tools/check_imports.mjs
 *
 * tools/imports.json has the layers, the features that may import another, with
 * the reason, and today's exceptions, with the task that removes them. A line
 * there that is not needed any more fails too, so that the lists only shrink.
 * No modules import each other in a circle either; an `import type` is left out
 * of that, as nothing of it is in the bundle.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join, posix, resolve } from 'node:path';
import ts from 'typescript';

const ROOT = resolve(import.meta.dirname, '..');
const SOURCES = join(ROOT, 'visiofirm/static/ts');

/** What a module imports of ours: `{ to, type }`, `type` when only types come from it. */
export function importsOf(module, text) {
    const found = [];
    const visit = (node) => {
        let name;
        let type = false;
        if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
            name = node.moduleSpecifier;
            type = Boolean(node.isTypeOnly || node.importClause?.isTypeOnly);
        } else if (ts.isImportTypeNode(node)) {
            name = node.argument.literal;
            type = true;
        } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
            [name] = node.arguments;
        }
        if (name?.text?.startsWith('.')) {
            found.push({ to: posix.join(posix.dirname(module), name.text).replace(/\.(js|ts)$/, ''), type });
        }
        ts.forEachChild(node, visit);
    };
    visit(ts.createSourceFile(`${module}.ts`, text, ts.ScriptTarget.Latest));
    return found;
}

const inside = (module, folder) => module === folder || module.startsWith(`${folder}/`);
const split = (line) => line.split(' -> ');

/** What is wrong with `modules`, each with its imports, by `rules`: a sentence for each. */
export function problems(modules, rules) {
    const { layers, 'between features': pairs, exceptions } = rules;
    const found = [];
    const folders = layers.flat().sort((a, b) => b.length - a.length);
    const folderOf = (module) => folders.find((folder) => inside(module, folder));
    const levelOf = (folder) => layers.findIndex((layer) => layer.includes(folder));
    const usedPairs = new Set();
    const usedExceptions = new Set();
    const breaches = new Map();
    /** Imports that could close a circle, exceptions left out. */
    const graph = new Map([...modules.keys()].map((module) => [module, new Set()]));

    for (const [module, imports] of modules) {
        const from = folderOf(module);
        if (!from) {
            found.push(`${module}.ts is in none of the folders of tools/imports.json`);
            continue;
        }
        for (const { to, type } of imports) {
            const target = folderOf(to);
            const line = `${module} -> ${to}`;
            if (!target) continue; // said above, of the module itself
            const pair = Object.keys(pairs).find((one) => split(one)[0] === from && inside(to, split(one)[1]));
            if (pair && from !== target) usedPairs.add(pair);
            const allowed = from === target || levelOf(from) < levelOf(target) || pair;
            if (!allowed) breaches.set(line, `${module}.ts imports ${to}.ts: ${from} may not import ${target}`);
            if (line in exceptions) usedExceptions.add(line);
            else if (!type) graph.get(module).add(to);
        }
    }
    for (const [line, text] of breaches) if (!(line in exceptions)) found.push(text);

    /** The way from one module to another along the imports, or null. */
    const way = (from, to) => {
        const before = new Map([[from, null]]);
        for (const module of before.keys()) {
            for (const next of graph.get(module) ?? []) {
                if (next === to) {
                    const steps = [to];
                    for (let at = module; at; at = before.get(at)) steps.unshift(at);
                    return steps;
                }
                if (!before.has(next)) before.set(next, module);
            }
        }
        return null;
    };
    const told = new Set();
    for (const module of graph.keys()) {
        const circle = told.has(module) ? null : way(module, module);
        if (!circle) continue;
        circle.forEach((one) => told.add(one));
        found.push(`a circle of imports: ${circle.join(' -> ')}`);
    }

    for (const line of Object.keys(exceptions)) {
        const [from, to] = split(line);
        if (!usedExceptions.has(line) || !(breaches.has(line) || way(to, from))) {
            found.push(`"${line}" is not an exception any more: remove it from tools/imports.json`);
        }
    }
    for (const pair of Object.keys(pairs)) {
        const [from, to] = split(pair);
        if (!usedPairs.has(pair)) found.push(`"${pair}" is not used: remove it from tools/imports.json`);
        if (Object.keys(pairs).some((one) => split(one)[0] === folderOf(to) && inside(from, folderOf(split(one)[1])))) {
            found.push(`"${pair}" goes both ways in tools/imports.json`);
        }
    }
    return found;
}

if (process.argv[1] === import.meta.filename) {
    const modules = new Map(readdirSync(SOURCES, { recursive: true })
        .filter((file) => file.endsWith('.ts') && !file.endsWith('.d.ts'))
        .map((file) => file.replaceAll('\\', '/').slice(0, -3)).sort()
        .map((module) => [module, importsOf(module, readFileSync(join(SOURCES, `${module}.ts`), 'utf8'))]));
    const found = problems(modules, JSON.parse(readFileSync(join(ROOT, 'tools/imports.json'), 'utf8')));
    for (const problem of found) console.error(problem);
    if (found.length) {
        console.error('\nWhere a module goes: docs/architecture.md, "Front-end".');
        process.exit(1);
    }
    console.log(`Imports: ${modules.size} modules, one way`);
}
