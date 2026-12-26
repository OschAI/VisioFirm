/**
 * Two people changed one thing: their changes put together, key by key.
 *
 * `read` is what both started from, `mine` what is in hand here, `theirs` what is
 * stored by now. What one side changed is taken; what both changed differently
 * is asked; and what was changed here of a class or task that is gone is named,
 * with its text. Nothing here touches the page: tools/merge.test.mjs tries every case.
 */
import type { AttributeDef, ClassDoc, ColumnDoc, JsonValue, ProjectSchemaDocument, Skeleton, TaskDoc } from '../../core/types.js';

export type Side = 'mine' | 'theirs';

/**
 * Something both changed, or for `lost` something changed here whose class or task is gone. Undefined: not there.
 * A class deleted here that can have another name by now has no `mine`, and those names in `theirs`.
 */
export interface Difference {
    /** Its answer goes by this: another one when the stored value changes again. */
    id: string;
    /** Where it is, in words. */
    where: string;
    mine: unknown;
    theirs: unknown;
}

export type Answers = ReadonlyMap<string, Side>;

export interface Merged<T> {
    value: T;
    /** Both changed these, and no answer was given; `value` has mine. */
    asked: Difference[];
    /** These fell away, and nobody was told yet. */
    lost: Difference[];
}

interface Run { answers: Answers; asked: Difference[]; lost: Difference[] }

/** How one kind of thing is merged. */
export type Rule<T> = (run: Run, path: readonly string[], read: T | undefined, mine: T | undefined, theirs: T | undefined) => T | undefined;

/** A value whose keys are in one order, and without those that say nothing: left out and null mean the same. */
function plain(value: unknown): unknown {
    if (Array.isArray(value)) return value.map(plain);
    if (value === null || typeof value !== 'object') return value ?? null;
    return Object.entries(value).filter(([, one]) => one !== null && one !== undefined)
        .sort(([a], [b]) => (a < b ? -1 : 1)).map(([key, one]) => [key, plain(one)]);
}

/** Whether two values say the same, whatever the order of their keys. */
export const same = (a: unknown, b: unknown): boolean => JSON.stringify(plain(a)) === JSON.stringify(plain(b));

const difference = (path: readonly string[], mine: unknown, theirs: unknown): Difference =>
    ({ id: JSON.stringify([path, plain(mine), plain(theirs)]), where: path.join(' › '), mine, theirs });

/** What it has under a key of its own: `constructor` can be the key of a field, and every object inherits one. */
const own = <T extends object, K extends keyof T>(from: T | undefined, key: K): T[K] | undefined =>
    (from && Object.hasOwn(from, key) ? from[key] : undefined);

/** One value, taken whole. */
function whole<T>(run: Run, path: readonly string[], read: T | undefined, mine: T | undefined, theirs: T | undefined): T | undefined {
    if (same(mine, read)) return theirs;
    if (same(theirs, read) || same(mine, theirs)) return mine;
    const both = difference(path, mine, theirs);
    const answer = run.answers.get(both.id);
    if (!answer) run.asked.push(both);
    return answer === 'theirs' ? theirs : mine;
}

/** Something with keys: each by its own rule, or whole. */
const record = <T extends object>(rules: { [K in keyof T]?: Rule<T[K]> } = {}): Rule<T> => (run, path, read, mine, theirs) => {
    if (!mine || !theirs) return whole(run, path, read, mine, theirs);
    const out: T = { ...theirs, ...mine };
    for (const key in out) {
        const value = (own(rules, key) ?? whole)(run, [...path, key.replaceAll('_', ' ')], own(read, key), own(mine, key), own(theirs, key));
        if (value === undefined) Reflect.deleteProperty(out, key);
        else out[key] = value;
    }
    return out;
};

/** Things by their names; a second one of a name, which the server refuses, is kept to be told of it. */
function byId<T>(items: readonly T[], idOf: (item: T) => string): Map<string, T> {
    const found = new Map<string, T>();
    for (const item of items) {
        let id = idOf(item);
        while (found.has(id)) id += ' (again)';
        found.set(id, item);
    }
    return found;
}

interface ListRule<T> {
    /** What one of them is called. */
    noun: string;
    idOf(item: T): string;
    item: Rule<T>;
    /** One gone from the server is not made again: what was changed of it here is named. */
    named?: boolean;
    /** `idOf` can change: one deleted here can be there under another name, which is told. */
    renamed?: boolean;
}

/** Things with a name of their own, each found by it; those only one side added keep their neighbours. */
const list = <T>({ noun, idOf, item, named = false, renamed = false }: ListRule<T>): Rule<T[]> => (run, path, read = [], mine = [], theirs = []) => {
    const [was, here, there] = [read, mine, theirs].map((items) => byId(items, idOf));
    const added = [...there.keys()].filter((id) => !was.has(id) && !here.has(id));
    const kept = new Map<string, T>();
    for (const id of new Set([...there.keys(), ...here.keys(), ...(renamed && added.length ? was.keys() : [])])) {
        const at = [...path, `${noun} “${id}”`];
        const [before, my, their] = [was.get(id), here.get(id), there.get(id)];
        if (named && before && !their) {
            const gone = difference(at, my, my ? undefined : added);
            if (!same(my, before) && !run.answers.has(gone.id)) run.lost.push(gone);
            continue;
        }
        const value = my && their ? item(run, at, before, my, their) : whole(run, at, before, my, their);
        if (value) kept.set(id, value);
    }
    const shared = (items: Map<string, T>): string[] => [...items.keys()].filter((id) => was.has(id) && here.has(id) && there.has(id));
    const order = whole(run, [...path, `order of each ${noun}`], shared(was), shared(here), shared(there));
    const [mineIds, theirIds] = [[...here.keys()], [...there.keys()]];
    const [first, second] = same(order, shared(there)) ? [theirIds, mineIds] : [mineIds, theirIds];
    const placed = first.filter((id) => kept.has(id));
    // From the end: the neighbour after each has its place by then.
    for (const id of second.filter((one) => kept.has(one) && !placed.includes(one)).reverse()) {
        const next = placed.indexOf(second[second.indexOf(id) + 1]);
        placed.splice(next < 0 ? placed.length : next, 0, id);
    }
    return placed.flatMap((id) => kept.get(id) ?? []);
};

const keyOf = ({ key }: { key: string }): string => key;
const attributes = list<AttributeDef>({ noun: 'attribute', idOf: keyOf, item: record() });
const classes = list<ClassDoc>({ noun: 'class', idOf: ({ name }) => name, item: record<ClassDoc>({ attributes }), named: true, renamed: true });
const config = record<Record<string, JsonValue>>();
const tasks = list<TaskDoc>({ noun: 'task', idOf: keyOf, item: record<TaskDoc>({ classes, config: (...states) => config(...states) }), named: true });
const parts = record<ProjectSchemaDocument>({
    tasks,
    fields: list<AttributeDef>({ noun: 'field', idOf: keyOf, item: record() }),
    columns: list<ColumnDoc>({ noun: 'column', idOf: keyOf, item: record() }),
    field_weights: (_run, _path, _read, _mine, theirs) => theirs, // below, once it is known which fields there are
});

/** A project.json; the weight of a field goes with the field. */
export const documentRule: Rule<ProjectSchemaDocument> = (run, path, read, mine, theirs) => {
    const out = parts(run, path, read, mine, theirs);
    if (!out) return out;
    const has = (key: string): boolean => out.fields.some((field) => field.key === key);
    const weights = (doc: ProjectSchemaDocument | undefined): Record<string, number> =>
        Object.fromEntries(Object.entries(doc?.field_weights ?? {}).filter(([key]) => has(key)));
    for (const [key, weight] of Object.entries(mine?.field_weights ?? {})) {
        const gone = difference([`weight of field “${key}”`], weight, undefined);
        const theirDoing = !has(key) && mine?.fields.some((field) => field.key === key);
        if (theirDoing && weight !== own(read?.field_weights, key) && !run.answers.has(gone.id)) run.lost.push(gone);
    }
    return { ...out, field_weights: record<Record<string, number>>()(run, ['weight of field'], weights(read), weights(mine), weights(theirs)) };
};

/** What the dialog of one class holds. */
export interface ClassParts {
    attributes: AttributeDef[];
    skeleton?: Skeleton | 'coco17' | null;
}
export const classRule: Rule<ClassParts> = record<ClassParts>({ attributes });

/** What a row of the task list holds. */
export const taskRule: Rule<{ name: string }> = record<{ name: string }>();

/** A class renamed by the person here: what they have in hand of it goes by the new name. */
export function renameClass(doc: ProjectSchemaDocument, taskKey: string | undefined, from: string, to: string): void {
    const classes = (taskKey === undefined ? doc.tasks[0] : doc.tasks.find(({ key }) => key === taskKey))?.classes ?? [];
    if (classes.some(({ name }) => name === to)) return;
    for (const cls of classes) if (cls.name === from) cls.name = to;
}

export function merge<T>(rule: Rule<T>, read: T, mine: T, theirs: T, answers: Answers = new Map()): Merged<T> {
    const run: Run = { answers, asked: [], lost: [] };
    return { value: structuredClone(rule(run, [], read, mine, theirs) ?? theirs), asked: run.asked, lost: run.lost };
}
