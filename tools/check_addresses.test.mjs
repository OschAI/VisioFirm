/** Names in addresses, and what tools/check_addresses.mjs finds: `node --test tools/check_addresses.test.mjs`. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { build } from 'esbuild';
import { problems } from './check_addresses.mjs';

/** A module of the pages, as they run it. */
async function load(name) {
    const { outputFiles: [{ text }] } = await build({ entryPoints: [`visiofirm/static/ts/core/${name}.ts`], bundle: true, format: 'esm', write: false });
    return import(`data:text/javascript;base64,${Buffer.from(text).toString('base64')}`);
}
const { project, segment } = await load('api/paths');
const pathOf = (name) => new URL(`${project('Cars')}/classes/${segment(name)}`, 'http://x').pathname;

test('a name stays one part of its address', () => {
    for (const name of ['car', 'a/b', '../..', '%2e%2e', '%2E%2E', '.%2e', '...', '..a', ' ..', '?dry', '#1', 'Straße']) {
        const path = pathOf(name);
        assert.equal(path.split('/').length, 5, path);
        assert.equal(decodeURIComponent(path.split('/')[4]), name);
    }
});

test('one that a browser folds away is an error', () => {
    for (const name of ['', '.', '..']) assert.throws(() => pathOf(name), /nothing was sent/);
    assert.throws(() => project('..'), /nothing was sent/);
});

test('no request goes to an address that the browser changed', async () => {
    const asked = [];
    globalThis.window = { location: { origin: 'http://x' }, addEventListener() {} };
    globalThis.location = { origin: 'http://x', href: 'http://x/', pathname: '/' };
    globalThis.document = { getElementById: () => null, addEventListener() {} };
    globalThis.fetch = async (url, { method }) => {
        asked.push(`${method} ${url}`);
        return new Response('{}');
    };
    const { send } = await load('http');
    for (const name of ['..', '.', '%2E%2E', '%2e.', '../../Cars', 'a b']) {
        await assert.rejects(send('DELETE', `/projects/Cars/classes/${name}`, { query: { dry_run: true } }), /nothing was sent/, name);
    }
    assert.deepEqual(asked, []);
    await send('DELETE', '/projects/Cars/classes/a%20b%2Fc?task=box', { query: { dry_run: true } });
    assert.deepEqual(asked, ['DELETE http://x/api/v1/projects/Cars/classes/a%20b%2Fc?task=box&dry_run=true']);
});

test('a name escaped anywhere else is found', () => {
    assert.equal(problems('visiofirm/static/ts/a.ts', 'x;\nconst a = `/classes/${encodeURIComponent(name)}`;').length, 1);
    assert.equal(problems('visiofirm/static/ts/a.ts', 'names.map(encodeURIComponent)').length, 1);
    assert.equal(problems('visiofirm/static/ts/core/api/paths.ts', 'encodeURIComponent(name)').length, 0);
    assert.equal(problems('visiofirm/templates/a.html', '<a href="/projects/{{ name }}/settings">').length, 1);
    assert.equal(problems('visiofirm/templates/a.html', '<a href="/projects/{{ name|segment }}/settings">').length, 0);
});
