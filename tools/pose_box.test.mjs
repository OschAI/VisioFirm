/** The box of a pose, from the server to the page and back: `node --test tools/pose_box.test.mjs`. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { build } from 'esbuild';

const { outputFiles: [bundle] } = await build({
    stdin: { contents: `export * from './core/api/wire.js'; export * from './core/annotypes/keypoints.js';`,
        resolveDir: 'visiofirm/static/ts', loader: 'ts' },
    bundle: true, format: 'esm', write: false,
});
const { fromServer, toServer, updateKeypointsBox } = await import(`data:text/javascript,${encodeURIComponent(bundle.text)}`);

const points = [[20, 20, 2], [30, 40, 2]];
const pose = (geometry, bbox) => ({
    id: 1, image_id: 1, type: 'keypoints', label: 'person', rotation: 0, task_id: null, run_id: null, confidence: null, bbox, geometry,
});

test('a box of its own goes back as it came', () => {
    const read = fromServer(pose({ points, bbox: [5, 5, 60, 80] }, [5, 5, 60, 80]));
    assert.deepEqual(toServer(read).bbox, [5, 5, 60, 80]);
    assert.deepEqual(toServer(read).keypoints, points);
});

test('a box of its own is dropped once a joint is moved', () => {
    const read = fromServer(pose({ points, bbox: [5, 5, 60, 80] }, [5, 5, 60, 80]));
    read.keypoints[0] = [10, 10, 2];
    updateKeypointsBox(read);
    assert.equal('bbox' in toServer(read), false);
    assert.deepEqual([read.x, read.y, read.width, read.height], [10, 10, 20, 30]);
});

test('without one the server makes the box', () => {
    assert.equal('bbox' in toServer(fromServer(pose({ points }, [20, 20, 10, 20]))), false);
});
