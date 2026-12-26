/** What editor/shared/merging.ts and tools/mergeMasks.ts make of two people's work on one image: `node --test tools/two_people.test.mjs`. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { build } from 'esbuild';

const { outputFiles: [bundle] } = await build({
    stdin: { contents: `export * from './core/annotypes/identity.js'; export * from './editor/shared/merging.js'; export * from './editor/tools/mergeMasks.js';`,
        resolveDir: 'visiofirm/static/ts', loader: 'ts' },
    bundle: true, format: 'esm', write: false,
});
const { copyShapes, mergeImage, mergeObjects } = await import(`data:text/javascript,${encodeURIComponent(bundle.text)}`);

const box = (label, x, more = {}) => ({ type: 'rect', label, x, y: 0, width: 5, height: 5, rotation: 0, isPreannotation: false, ...more });
const guess = (label, x, more = {}) => box(label, x, { isPreannotation: true, confidence: 0.9, ...more });
const names = (all) => all.map((a) => `${a.label}${a.isPreannotation ? '?' : ''}@${a.x}`).sort().join(' ');
/** The page's objects after `edit`, merged with what `theirs` makes of the same ones. */
function merged(read, edit, theirs, oneOnly) {
    const mine = edit(copyShapes(read)) ?? [];
    // The page edits the very objects it read; what it remembers of them is a copy.
    const base = copyShapes(read);
    const own = mine.map((a) => (typeof a === 'number' ? read[a] : a));
    return mergeObjects(own, base, theirs, oneOnly);
}

/** What one may do to an object: what it is then. Two that move it alike do the same. */
const DEEDS = {
    'left alone': (a) => a, moved: (a, by) => ({ ...a, x: a.x + by }), 'moved alike': (a) => ({ ...a, x: a.x + 1 }),
    'given a class': (a, by) => ({ ...a, label: by === 2 ? 'tram' : 'bus' }), 'given that class': (a) => ({ ...a, label: 'truck' }),
    'accepted, or written on': (a) => (a.isPreannotation ? { ...a, isPreannotation: false } : { ...a, attributes: { seen: true } }),
    deleted: () => null,
};
const said = (a) => a && `${a.label}${a.isPreannotation ? '?' : ''}@${a.x}${a.attributes ? '+' : ''}`;
const all = (annotations) => annotations.map(said).sort().join(' ');

test('one object, whatever two people did to it', () => {
    for (const made of [box, guess]) for (const more of [{}, { track_id: 7 }]) for (const [mineDid, mine] of Object.entries(DEEDS)) for (const [theyDid, theirs] of Object.entries(DEEDS)) {
        const what = `${made.name} ${JSON.stringify(more)}: ${mineDid} here, ${theyDid} there`;
        const others = [box('far', 90), guess('far', 95)];
        const read = [made('van', 10, more), ...others];
        const base = copyShapes(read);
        const [was] = read;
        const own = mine(was, 2);
        const page = [...(own ? [Object.assign(was, own)] : []), ...others];
        // Of the server: other objects, with nothing to tell which they were.
        const there = structuredClone([theirs(base[0], 3), base[1], base[2]].filter(Boolean));
        const [w, m, t] = [said(base[0]), said(own), said(theirs(base[0], 3))];
        const asked = m !== w && t !== w && m !== t;
        const wanted = m === t ? [m] : m === w ? [t] : t === w ? [m] : [m, t];
        const result = mergeObjects(page, base, there);
        const kept = (one) => [one, said(others[0]), said(others[1])].filter(Boolean).sort().join(' ');
        assert.equal(all(result.annotations), [...wanted, 'far@90', 'far?@95'].filter(Boolean).sort().join(' '), what);
        assert.equal(result.asked.length > 0, asked, what);
        const tracks = result.annotations.map(({ track_id }) => track_id).filter(Boolean);
        assert.equal(new Set(tracks).size, tracks.length, `${what}: a track is on a frame once`);
        if (!asked) continue;
        for (const [side, one] of [['mine', m], ['theirs', t]]) {
            const answered = result.keep(side, copyShapes(result.annotations));
            assert.equal(all(answered), kept(one), `${what}, keep ${side}`);
            if (more.track_id && one) assert.equal(answered.find((a) => said(a) === one).track_id, 7, `${what}, keep ${side}: its track`);
        }
    }
});

test('left alone here, a suggestion is as they left it', () => {
    const read = [guess('car', 0), guess('van', 9), guess('bus', 20)];
    const { annotations, asked, taken, gone } = merged(read, () => [0, 1, 2], [box('car', 0), box('van', 14)]);
    assert.equal(names(annotations), 'car@0 van@14');
    assert.deepEqual(asked, []);
    assert.deepEqual([taken, gone], [2, 1]);
});

test('rejected or deleted here and accepted there, it is theirs and is asked about', () => {
    const read = [guess('car', 0), guess('van', 9)];
    const result = merged(read, () => [0], [guess('car', 0), box('van', 9)]);
    assert.equal(names(result.annotations), 'car?@0 van@9');
    assert.deepEqual(result.asked, ['van']);
    assert.equal(names(result.keep('mine', copyShapes(result.annotations))), 'car?@0');
});

test('accepted here, it stays; where they decided otherwise, both do', () => {
    const read = [guess('car', 0), guess('van', 9), guess('bus', 20)];
    const base = copyShapes(read);
    for (const one of read) one.isPreannotation = false;
    read[1].x = 11;
    const { annotations, asked } = mergeObjects(read, base, [guess('car', 0), box('van', 9)]);
    assert.equal(names(annotations), 'bus@20 car@0 van@11 van@9');
    assert.deepEqual(asked, ['van', 'van', 'bus']);
});

test('deleted on one side and left alone on the other, it is gone; what they added is here', () => {
    const { annotations, asked } = merged([box('car', 0), box('van', 9)], () => [1], [box('car', 0), box('bus', 20)]);
    assert.equal(names(annotations), 'bus@20');
    assert.deepEqual(asked, []);
});

test('what they wrote on an annotation left alone here is taken, and not over what was written here', () => {
    const read = [box('car', 0, { text: 'a' }), box('van', 9, { text: 'b' })];
    const base = copyShapes(read);
    read[1].text = 'mine';
    const { annotations } = mergeObjects(read, base, [box('car', 0, { text: 'theirs' }), box('van', 9, { text: 'theirs' })]);
    assert.deepEqual(annotations.map(({ text }) => text), ['theirs', 'mine', 'theirs']);
});

test('on a frame a track is the object, wherever each put it', () => {
    const read = [guess('car', 0, { track_id: 1 }), guess('car', 9, { track_id: 2 })];
    const { annotations, asked } = merged(read, () => [0], [box('car', 3, { track_id: 1 }), box('car', 12, { track_id: 2 })]);
    assert.equal(names(annotations), 'car@12 car@3');
    assert.deepEqual(asked, ['car']);
});

test('an image has one class: theirs, until one\'s own is chosen', () => {
    const of = (label, isPreannotation = false) => ({ type: 'classification', label, isPreannotation });
    const base = [of('van', true)];
    const result = mergeObjects([of('car')], base, [of('van')], () => true);
    assert.deepEqual(result.annotations.map(({ label }) => label), ['van']);
    assert.deepEqual(result.asked, ['car', 'van']);
    assert.deepEqual(result.keep('mine', result.annotations).map(({ label }) => label), ['car']);
    // Neither was suggested, and one of them is as it was read.
    assert.deepEqual(mergeObjects([of('car')], [], [of('bus')], () => true).asked, ['car', 'bus']);
    // They rejected what was suggested, and this page picked another.
    const picked = mergeObjects([of('car')], base, [], () => true);
    assert.deepEqual([names(picked.annotations), picked.asked, picked.keep('theirs', picked.annotations)], ['car@undefined', ['car'], []]);
    assert.deepEqual(mergeObjects([of('car')], [of('car')], [of('bus')], () => true).annotations.map(({ label }) => label), ['bus']);
});

/** A map of one row, a letter for each class and a dot for none, as masks. */
const masks = (row, isPreannotation = false) => [...new Set(row.replaceAll('.', ''))].map((label) => {
    const counts = [0];
    [...row].forEach((letter, at) => {
        if ((letter === label) !== (counts.length % 2 === 0)) counts.push(0);
        counts[counts.length - 1]++;
        return at;
    });
    const x = row.indexOf(label);
    return { type: 'mask', label, isPreannotation, mask: { size: [1, row.length], counts }, x, y: 0, width: row.lastIndexOf(label) + 1 - x, height: 1 };
});
const rowOf = (annotations, length) => {
    const row = Array(length).fill('.');
    for (const { label, mask: { counts } } of annotations.filter((a) => !a.isPreannotation)) {
        let at = 0;
        counts.forEach((count, run) => { for (let i = 0; i < count; i++, at++) if (run % 2) row[at] = label; });
    }
    return row.join('');
};

test('a label map is merged pixel by pixel', () => {
    //                      kept, painted here, there, by both, erased here, there, by one and painted by the other
    const [base, mine, theirs] = ['aaaa.aaaa', 'abad..aab', 'aacec.a.a'.replace('c.a', 'aa.')].map((row) => masks(row));
    const result = mergeImage(mine, base, theirs, () => false);
    const [b, m, t] = [base, mine, theirs].map((all) => rowOf(all, 9));
    const expected = [...b].map((was, i) => (t[i] === was || (m[i] !== was && t[i] === '.') ? m[i] : t[i])).join('');
    assert.equal(rowOf(result.annotations, 9), expected);
    assert.deepEqual(result.asked.toSorted(), ['d', 'e']);
    assert.equal(rowOf(result.keep('mine', result.annotations), 9), expected.replace('e', 'd'));
});

test('a mask they accepted is theirs, also where it was rejected here', () => {
    const guesses = [...masks('vv....', true), ...masks('...bb.', true)];
    const result = mergeImage([guesses[1]], copyShapes(guesses), [...masks('vv.bb.')], () => false);
    assert.equal(rowOf(result.annotations, 6), 'vv.bb.');
    assert.deepEqual(result.asked, ['v']);
    assert.equal(rowOf(result.keep('mine', result.annotations), 6), '...bb.');
    assert.equal(result.annotations.filter((a) => a.isPreannotation).length, 0);
});

test('a mask accepted here and rejected there stays, and is asked about', () => {
    const guesses = masks('vv....', true);
    const result = mergeImage(masks('vv.b..'), copyShapes(guesses), [], () => false);
    assert.equal(rowOf(result.annotations, 6), 'vv.b..');
    assert.deepEqual(result.asked, ['v']);
    assert.equal(rowOf(result.keep('theirs', result.annotations), 6), '...b..');
    assert.deepEqual(mergeImage(masks('vv....'), copyShapes(guesses), masks('vv....'), () => false).asked, []);
});

test('two suggestions in one place are two', () => {
    const read = [guess('car', 0, { origin: 'model:a' }), guess('car', 0, { origin: 'model:b', confidence: 0.5 })];
    const { annotations, asked } = merged(read, () => [0, 1], [box('car', 0), box('car', 0)]);
    assert.equal(names(annotations), 'car@0 car@0');
    assert.deepEqual(asked, []);
});

test('the page\'s own object stays where nothing changed, and what both added is there once', () => {
    const read = [box('car', 0), box('van', 9.26)];
    const base = copyShapes(read);
    const added = box('bus', 30);
    const { annotations, asked, taken } = mergeObjects([...read, added], base, [box('car', 0), box('van', 9.2604), box('bus', 30), box('tram', 50)]);
    assert.ok(annotations.includes(read[0]) && annotations.includes(read[1]) && annotations.includes(added));
    assert.equal(names(annotations), 'bus@30 car@0 tram@50 van@9.26');
    assert.deepEqual([asked, taken], [[], 1]);
});

test('a merge that was saved and undone is made again with nothing there twice', () => {
    const read = [guess('car', 0)];
    const base = copyShapes(read);
    read[0].x = 2;
    const { annotations, asked } = mergeObjects(read, base, [box('car', 0), guess('car', 2)]);
    assert.equal(names(annotations), 'car?@2 car@0');
    assert.deepEqual(asked, []);
});

test('an object edited between two merges is taken as it is by then', () => {
    const read = [box('car', 0)];
    const first = mergeObjects(read, copyShapes(read), [box('car', 0), box('van', 50)]);
    const base = copyShapes(first.annotations);
    first.annotations[0].x = 2;
    const { annotations, asked } = mergeObjects(first.annotations, base, [box('car', 2), box('van', 50)]);
    assert.equal(names(annotations), 'car@2 van@50');
    assert.deepEqual(asked, []);
});

test('what they deleted is counted, a cleared picture as well', () => {
    const read = [box('car', 0), guess('van', 40), box('bus', 80)];
    const { annotations, asked, gone } = merged(read, () => [0, 1, 2], []);
    assert.deepEqual([annotations, asked, gone], [[], [], 3]);
    assert.equal(mergeImage(masks('aa.b'), masks('aa.b'), [], () => false).gone, 2);
});

test('a track that a save gave it does not make an object changed here', () => {
    const read = [box('car', 0), box('van', 40)];
    const base = copyShapes(read);
    read.forEach((one, i) => { one.track_id = i + 1; });
    const { annotations, asked } = mergeObjects(read, base, [box('car', 3)]);
    assert.equal(names(annotations), 'car@3');
    assert.deepEqual(asked, []);
});

/** The same numbers in every run. */
function numbers(seed) {
    let at = seed;
    return () => {
        at = (at + 0x6D2B79F5) | 0;
        let t = Math.imul(at ^ (at >>> 15), 1 | at);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

/** Boxes 30 px wide: how far apart, and in how many rows. */
const CROWDS = { 'over one another': [3, 1], near: [12, 1], 'in rows': [12, 4], apart: [80, 1] };

test('in a crowd nothing is lost, whatever each did and whoever is kept', () => {
    const random = numbers(20261224);
    const some = (all) => all[Math.floor(random() * all.length)];
    for (const [crowd, [gap, rows]] of Object.entries(CROWDS)) for (const chance of [0.1, 0.3]) for (let run = 0; run < 1500; run++) {
        const read = Array.from({ length: 2 + Math.floor(random() * 12) }, (_, i) => some([box, guess])('car', 100 + Math.floor(i / rows) * gap,
            { y: (i % rows) * gap, width: 30, height: 30 }));
        const [base, there] = [copyShapes(read), structuredClone(read)];
        const across = () => (1 + random() * 20) * some([-1, 1]);
        /** What one makes of a list, each still known by its number; what is deleted is null. */
        const edit = (all) => all.map((one) => {
            if (random() >= chance) return { one };
            const deed = some(['moved', 'moved', 'classed', 'accepted', 'deleted']);
            if (deed === 'moved') Object.assign(one, { x: one.x + across(), y: one.y + across() });
            if (deed === 'classed') one.label = some(['van', 'bus']);
            if (deed === 'accepted' && one.isPreannotation) one.isPreannotation = false;
            else if (deed === 'accepted') return { one };
            return { one: deed === 'deleted' ? null : one, changed: true };
        });
        const [mine, theirs] = [edit(read), edit(there)];
        const added = [box('car', 100 + random() * 200, { y: 1, width: 30, height: 30 })];
        const list = (side) => side.flatMap(({ one }) => one ?? []);
        const [own, others] = [list(mine), [...list(theirs), ...(random() < chance ? added : [])]];
        const before = [copyShapes(own), structuredClone(others)];
        const result = mergeObjects(own, base, others);
        const what = `${crowd}, ${chance}, run ${run}`;
        const text = (one) => JSON.stringify([one.label, one.isPreannotation, one.x, one.y]);
        /** Those of a side that ought to be there and are not: `given` says which may be gone. */
        const check = (annotations, given, when) => {
            const left = new Set(annotations.map(text));
            const both = (i) => mine[i].changed && theirs[i].changed;
            const lost = [
                ...mine.filter(({ one, changed }, i) => one && !left.has(text(one)) && !(theirs[i].changed && (!changed || (given === 'theirs' && both(i))))),
                ...theirs.filter(({ one, changed }, i) => one && !left.has(text(one)) && !(mine[i].changed && (!changed || (given === 'mine' && both(i))))),
            ];
            assert.equal(lost.length, 0, `${what}, ${when}: ${JSON.stringify({ base, mine, theirs, annotations })}`);
            // One they added where they deleted another reads as that one moved: it is asked about, and goes only with that.
            const isMoved = given === 'mine' && theirs.some(({ one }, i) => !one && mine[i].changed);
            if (others.includes(added[0]) && !isMoved) assert.ok(left.has(text(added[0])), `${what}, ${when}: the one they added`);
            assert.equal(left.size, annotations.length, `${what}, ${when}: one is there twice`);
        };
        check(result.annotations, null, 'merged');
        const differ = mine.some(({ one, changed }, i) => changed && theirs[i].changed && (one && text(one)) !== (theirs[i].one && text(theirs[i].one)));
        if (differ) assert.ok(result.asked.length, `${what}: asked`);
        // One both deleted may be another that they moved.
        const isGone = mine.some(({ one }, i) => !one && !theirs[i].one);
        if (crowd === 'apart' && !isGone) assert.equal(result.asked.length > 0, differ, `${what}: asked only about what both changed`);
        for (const side of ['mine', 'theirs']) check(result.keep(side, result.annotations), side, `keep ${side}`);
        assert.deepEqual([own, others].map((all) => all.map(text)), before.map((all) => all.map(text)));
    }
});
