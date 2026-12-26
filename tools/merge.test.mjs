/** What project/schema/merge.ts makes of two people's changes: `node --test tools/merge.test.mjs`. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { build } from 'esbuild';

const { outputFiles: [bundle] } = await build({
    entryPoints: ['visiofirm/static/ts/project/schema/merge.ts'], bundle: true, format: 'esm', write: false,
});
const { classRule, documentRule, merge, renameClass, same, taskRule } = await import(`data:text/javascript,${encodeURIComponent(bundle.text)}`);

const START = {
    media: 'image',
    tasks: [
        { key: 'box', name: 'Box', type: 'box', agreement_weight: 1, config: { min: 1 }, classes: [
            { name: 'car', attributes: [{ key: 'colour', type: 'text' }, { key: 'size', type: 'select', options: ['s', 'l'] }] },
            { name: 'van', attributes: [] }] },
        { key: 'lane', name: 'Lane', type: 'polyline', classes: [{ name: 'kerb', attributes: [] }] },
    ],
    fields: [{ key: 'site', type: 'text' }, { key: 'note', type: 'text' }],
    columns: [{ key: 'cars', name: 'Cars', source: { type: 'count', task: 'box', cls: 'car' } }],
    field_weights: { site: 1 },
};
const changed = (how) => {
    const doc = structuredClone(START);
    how(doc);
    return doc;
};
const nothing = () => {};
const names = (items) => items.map(({ key, name }) => key ?? name).join();
/** The document that two changes of START give, and what is asked and named. */
function both(mine, theirs, side) {
    const [here, there] = [changed(mine), changed(theirs)];
    const first = merge(documentRule, START, here, there);
    if (!side) return first;
    const answers = new Map([...first.asked, ...first.lost].map(({ id }) => [id, side]));
    return merge(documentRule, START, here, there, answers);
}
/** They are merged without a question. */
function quiet(mine, theirs) {
    const { value, asked, lost } = both(mine, theirs);
    assert.deepEqual([asked, lost], [[], []]);
    return value;
}
const where = (list) => list.map((one) => one.where);

test('what one side changed is taken, whichever side', () => {
    const rename = (doc) => { doc.tasks[0].name = 'Vehicles'; };
    assert.deepEqual(quiet(nothing, rename), changed(rename));
    assert.deepEqual(quiet(rename, nothing), changed(rename));
    assert.deepEqual(quiet(rename, rename), changed(rename));
});

test('changes of different keys of one thing both stand', () => {
    const value = quiet(
        (doc) => { doc.tasks[0].classes[0].attributes[0].required = true; doc.tasks[0].agreement_weight = 2; doc.tasks[0].config.max = 9; },
        (doc) => { doc.tasks[0].classes[0].attributes[0].hotkey = '3'; doc.tasks[0].name = 'Vehicles'; doc.tasks[0].classes[0].hotkey = 'v'; });
    const [box] = value.tasks;
    assert.deepEqual([box.name, box.agreement_weight, box.config, box.classes[0].hotkey], ['Vehicles', 2, { min: 1, max: 9 }, 'v']);
    assert.deepEqual(box.classes[0].attributes[0], { key: 'colour', type: 'text', hotkey: '3', required: true });
});

test('an order of keys, and a setting that says nothing, are no change', () => {
    assert.ok(same({ a: 1, b: { c: [1], d: null } }, { b: { c: [1] }, a: 1 }));
    assert.ok(!same([1, 2], [2, 1]));
    const reordered = (doc) => { doc.tasks[0].classes[0].attributes[1] = { options: ['s', 'l'], type: 'select', key: 'size', hotkey: null }; };
    const value = quiet(reordered, (doc) => { doc.tasks[0].classes[0].attributes[1].required = true; });
    assert.equal(value.tasks[0].classes[0].attributes[1].required, true);
});

test('what both changed differently is asked, and answered', () => {
    const mine = (doc) => { doc.tasks[0].name = 'Mine'; };
    const theirs = (doc) => { doc.tasks[0].name = 'Theirs'; };
    const { asked, value } = both(mine, theirs);
    assert.deepEqual(asked.map(({ where: at, mine: here, theirs: there }) => [at, here, there]), [['tasks › task “box” › name', 'Mine', 'Theirs']]);
    assert.equal(value.tasks[0].name, 'Mine');
    assert.deepEqual([both(mine, theirs, 'theirs').asked, both(mine, theirs, 'theirs').value.tasks[0].name], [[], 'Theirs']);
    assert.equal(both(mine, theirs, 'mine').value.tasks[0].name, 'Mine');
});

test('an answer is for the value that was shown', () => {
    const mine = changed((doc) => { doc.tasks[0].name = 'Mine'; });
    const first = merge(documentRule, START, mine, changed((doc) => { doc.tasks[0].name = 'Theirs'; }));
    const again = merge(documentRule, START, mine, changed((doc) => { doc.tasks[0].name = 'Later' ; }), new Map([[first.asked[0].id, 'theirs']]));
    assert.equal(again.asked.length, 1);
});

test('added by both sides, both are there, and what was stored keeps its order', () => {
    const value = quiet(
        (doc) => { doc.fields.splice(1, 0, { key: 'mine', type: 'text' }); doc.tasks[0].classes.push({ name: 'mine', attributes: [] }); },
        (doc) => { doc.fields.push({ key: 'theirs', type: 'text' }); doc.tasks[0].classes.push({ name: 'theirs', attributes: [] }); });
    assert.equal(names(value.fields), 'site,mine,note,theirs');
    assert.equal(names(value.tasks[0].classes), 'car,van,theirs,mine');
});

test('added by both under one key, they are one, and asked where they differ', () => {
    const add = (type) => (doc) => { doc.fields.push({ key: 'new', type, required: true }); };
    assert.equal(names(quiet(add('text'), add('text')).fields), 'site,note,new');
    assert.deepEqual(where(both(add('text'), add('number')).asked), ['fields › field “new” › type']);
});

test('removed on one side it is gone, unless the other changed it: that is asked', () => {
    const remove = (doc) => { doc.fields.pop(); };
    const change = (doc) => { doc.fields[1].required = true; };
    assert.equal(names(quiet(remove, nothing).fields), 'site');
    assert.equal(names(quiet(nothing, remove).fields), 'site');
    assert.equal(names(quiet(remove, remove).fields), 'site');
    assert.deepEqual(where(both(remove, change).asked), ['fields › field “note”']);
    assert.equal(names(both(remove, change, 'mine').value.fields), 'site');
    assert.equal(names(both(remove, change, 'theirs').value.fields), 'site,note');
    assert.equal(names(both(change, remove, 'mine').value.fields), 'site,note');
    assert.equal(names(both(change, remove, 'theirs').value.fields), 'site');
});

test('a class or task gone from the server is not made again, and what was changed of it is named with its text', () => {
    const typed = (doc) => { doc.tasks[0].classes[0].attributes.push({ key: 'mine', type: 'text' }); };
    const rename = (doc) => { doc.tasks[0].classes[0].name = 'auto'; };
    const { value, asked, lost } = both(typed, rename);
    assert.deepEqual([names(value.tasks[0].classes), asked, where(lost)], ['auto,van', [], ['tasks › task “box” › classes › class “car”']]);
    assert.equal(names(lost[0].mine.attributes), 'colour,size,mine');
    assert.deepEqual(where(both(typed, (doc) => { doc.tasks.shift(); }).lost), ['tasks › task “box”']);
    assert.deepEqual(both(typed, rename, 'theirs').lost, [], 'told once');
    assert.equal(names(quiet(nothing, rename).tasks[0].classes), 'auto,van');
});

test('an order changed on one side is taken, on both it is asked', () => {
    const more = (doc) => { doc.fields.push({ key: 'third', type: 'text' }); };
    const turn = (doc) => { doc.fields.reverse(); };
    assert.equal(names(quiet(turn, more).fields), 'note,site,third');
    assert.equal(names(quiet(more, turn).fields), 'note,site,third');
    const three = (order) => ({ ...START, fields: order.map((key) => ({ key, type: 'text' })) });
    const { asked } = merge(documentRule, three(['a', 'b', 'c']), three(['b', 'a', 'c']), three(['a', 'c', 'b']));
    assert.deepEqual(where(asked), ['fields › order of each field']);
});

test('the weight of a field goes with it, and one set here is named', () => {
    const weigh = (doc) => { doc.field_weights = { site: 3 }; };
    const remove = (doc) => { doc.fields.shift(); doc.field_weights = {}; };
    const { value, lost, asked } = both(weigh, remove);
    assert.deepEqual([value.field_weights, where(lost), asked], [{}, ['weight of field “site”'], []]);
    assert.deepEqual(quiet(nothing, remove).field_weights, {});
    assert.deepEqual(quiet(weigh, (doc) => { doc.field_weights.note = 2; }).field_weights, { site: 3, note: 2 });
    assert.deepEqual(where(both(weigh, (doc) => { doc.field_weights.site = 4; }).asked), ['weight of field › site']);
});

test('the dialog of a class, and a row of the task list', () => {
    const attributes = [{ key: 'colour', type: 'text' }];
    const point = (name) => ({ name, points: [{ name }], edges: [], flip: [] });
    const { value, asked } = merge(classRule, { attributes, skeleton: null },
        { attributes: [{ ...attributes[0], required: true }], skeleton: point('a') }, { attributes: [{ ...attributes[0], hotkey: '3' }], skeleton: point('b') });
    assert.deepEqual([value.attributes, where(asked)], [[{ ...attributes[0], hotkey: '3', required: true }], ['skeleton']]);
    assert.deepEqual(where(merge(taskRule, { name: 'Box' }, { name: 'Cars' }, { name: 'Vehicles' }).asked), ['name']);
});

test('two new attributes with one key are both kept, for the server to refuse', () => {
    const typed = [{ key: 'twin', type: 'text' }, { key: 'twin', type: 'number' }];
    const { value, asked } = merge(classRule, { attributes: [] }, { attributes: typed }, { attributes: [{ key: 'theirs', type: 'text' }] });
    assert.deepEqual([value.attributes.map(({ key, type }) => `${key} ${type}`), asked], [['theirs text', 'twin text', 'twin number'], []]);
});

test('names that every object inherits are names like others', () => {
    const add = (doc) => {
        doc.fields.push({ key: 'constructor', type: 'text' }, { key: 'valueOf', type: 'text' });
        doc.field_weights.constructor = 2;
        doc.tasks[0].config.toString = 'x';
        doc.tasks[0].classes.push({ name: 'hasOwnProperty', attributes: [] });
    };
    const rename = (doc) => { doc.tasks[0].name = 'Vehicles'; };
    const wanted = changed((doc) => { add(doc); rename(doc); });
    assert.deepEqual(quiet(add, rename), wanted);
    assert.deepEqual(quiet(rename, add), wanted);
});

test('a class deleted here and renamed there stays under its new name, which is told once', () => {
    const remove = (doc) => { doc.tasks[0].classes.shift(); };
    const rename = (doc) => { doc.tasks[0].classes[0].name = 'auto'; };
    const { value, asked, lost } = both(remove, rename);
    assert.deepEqual([names(value.tasks[0].classes), asked], ['auto,van', []]);
    assert.deepEqual(lost.map(({ where: at, mine, theirs }) => [at, mine, theirs]), [['tasks › task “box” › classes › class “car”', undefined, ['auto']]]);
    assert.deepEqual(both(remove, rename, 'theirs').lost, []);
    assert.equal(names(quiet(remove, remove).tasks[0].classes), 'van');
});

test('a class renamed by oneself has its new name in what is in hand, and nothing is told', () => {
    const [read, mine] = [changed(nothing), changed((doc) => { doc.tasks[0].classes[0].attributes.push({ key: 'mine', type: 'text' }); })];
    for (const doc of [read, mine]) renameClass(doc, 'box', 'car', 'auto');
    const { value, asked, lost } = merge(documentRule, read, mine, changed((doc) => { doc.tasks[0].classes[0].name = 'auto'; }));
    assert.deepEqual([asked, lost, names(value.tasks[0].classes), names(value.tasks[0].classes[0].attributes)], [[], [], 'auto,van', 'colour,size,mine']);
    renameClass(mine, 'box', 'van', 'auto');
    assert.equal(names(mine.tasks[0].classes), 'auto,van', 'a name that is there already is not given twice');
});

test('nothing it was given is changed', () => {
    const [mine, theirs] = [changed((doc) => { doc.fields.pop(); }), changed((doc) => { doc.tasks[0].name = 'x'; })];
    const before = JSON.stringify([START, mine, theirs]);
    const { value } = merge(documentRule, START, mine, theirs);
    value.tasks[0].classes[0].attributes.length = 0;
    assert.equal(JSON.stringify([START, mine, theirs]), before);
});
