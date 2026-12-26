/** What tools/check_imports.mjs finds: `node --test tools/check_imports.test.mjs`. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { importsOf, problems } from './check_imports.mjs';

const RULES = {
    layers: [['pages'], ['editor', 'editor/shared', 'video'], ['ui'], ['core']],
    'between features': {},
    exceptions: {},
};
/** The problems of modules given as `{ name: text }`. */
const check = (sources, rules = {}) => problems(
    new Map(Object.entries(sources).map(([name, text]) => [name, importsOf(name, text)])), { ...RULES, ...rules });

test('every way to import is seen', () => {
    assert.deepEqual(importsOf('ui/a', `
        import '../core/a.js';
        import { x, type X } from './b.js';
        import type { Y } from '../core/c.js';
        export { z } from './d.js';
        const late = () => import('./e.js');
        type T = import('../core/f.js').T;
        import * as three from 'three';
    `), [
        { to: 'core/a', type: false }, { to: 'ui/b', type: false }, { to: 'core/c', type: true },
        { to: 'ui/d', type: false }, { to: 'ui/e', type: false }, { to: 'core/f', type: true },
    ]);
});

test('down is allowed, up and across are not, types included', () => {
    assert.deepEqual(check({ 'pages/p': "import '../video/a.js';", 'video/a': "import '../core/c.js';", 'core/c': '' }), []);
    assert.match(check({ 'core/c': "import type { A } from '../ui/a.js';", 'ui/a': '' })[0], /core may not import ui/);
    assert.match(check({ 'video/a': "import '../editor/b.js';", 'editor/b': '' })[0], /video may not import editor/);
});

test('a pair of features is allowed one way, for the folder it names, while it is used', () => {
    const pair = { 'between features': { 'video -> editor/shared': 'both use it' } };
    const shared = { 'video/a': "import '../editor/shared/b.js';", 'editor/shared/b': '' };
    assert.deepEqual(check(shared, pair), []);
    assert.match(check({ ...shared, 'video/c': "import '../editor/d.js';", 'editor/d': '' }, pair)[0], /video may not import editor/);
    assert.match(check({ 'video/a': '' }, pair)[0], /is not used/);
    const both = { 'between features': { 'video -> editor': '', 'editor -> video': '' } };
    assert.match(check({ 'video/a': "import '../editor/b.js';", 'editor/b': '', 'editor/c': "import '../video/d.js';", 'video/d': '' }, both)[0], /both ways/);
});

test('a circle is found, unless only types close it', () => {
    const circle = { 'ui/a': "import './b.js';", 'ui/b': "import './c.js';", 'ui/c': "import './a.js';" };
    assert.deepEqual(check(circle), ['a circle of imports: ui/a -> ui/b -> ui/c -> ui/a']);
    assert.deepEqual(check({ ...circle, 'ui/c': "import type { A } from './a.js';" }), []);
});

test('an exception holds until it is not needed', () => {
    const circle = { 'ui/a': "import './b.js';", 'ui/b': "import './a.js';" };
    const listed = { exceptions: { 'ui/b -> ui/a': 'Task 4' } };
    assert.deepEqual(check(circle, listed), []);
    assert.match(check({ ...circle, 'ui/a': '' }, listed)[0], /not an exception any more/);
    assert.match(check({ ...circle, 'ui/b': '' }, listed)[0], /not an exception any more/);
});

test('a file beside the folders is refused', () => {
    assert.match(check({ loose: '' })[0], /none of the folders/);
});
