/** What the suites of late answers share: a depth map without a model, and a project with a queue. */
import { call, RUN } from './keyboard-lib.mjs';

/** A wall of points 6 m away, packed as the server packs a cloud. */
function wall() {
    const side = 80;
    const count = side * side;
    const packed = Buffer.alloc(64 + count * 15, 200);
    packed.write('VFPC', 0, 'latin1');
    packed.writeUInt32LE(2, 4);
    packed.writeUInt32LE(count, 8);
    [500, 500, 320, 240, 1, 0, 0, 0, 1, 0, 0, 0, 1].forEach((value, i) => packed.writeFloatLE(value, 12 + 4 * i));
    for (let i = 0; i < count; i++) {
        [(i % side) / 10 - 4, Math.floor(i / side) / 10 - 4, 6].forEach((value, axis) => packed.writeFloatLE(value, 64 + 12 * i + 4 * axis));
    }
    return packed;
}

/** The depth of the images `known`, or of none, without a model: its picture is of their size, and one colour. */
export async function depthOf(page, known) {
    const preview = await page.evaluate(() => {
        const canvas = Object.assign(document.createElement('canvas'), { width: 640, height: 480 });
        canvas.getContext('2d').fillStyle = '#73f';
        canvas.getContext('2d').fillRect(0, 0, 640, 480);
        return canvas.toDataURL();
    });
    const map = { image: '', url: preview, preview_url: preview, model: 'late', min_depth: 1, max_depth: 9, camera: null };
    const estimated = [];
    await page.route(/\/images\/[^/]+\/(depth|camera|pointcloud)(\?|$)/, async (route) => {
        const [, name, what] = /\/images\/([^/]+)\/(\w+)/.exec(route.request().url());
        if (what === 'camera') {
            return route.fulfill({ json: { fx: 500, fy: 500, cx: 320, cy: 240, hfov_degrees: 60, inferred: false, has_depth: known.includes(name) } });
        }
        if (what === 'pointcloud') return route.fulfill({ contentType: 'application/octet-stream', body: wall() });
        if (route.request().method() === 'POST') {
            estimated.push(name);
            if (!known.includes(name)) known.push(name);
        }
        return route.fulfill({ json: { ...map, image: name } });
    });
    return estimated;
}

/** A shared project, which has a queue, and images drawn in the page. */
export async function sharedProject(page, title, names) {
    const project = `${title} ${RUN}`;
    const org = (await call(page, 'POST', '/orgs', { name: `${title} Lab ${RUN}` })).slug;
    await call(page, 'POST', '/projects', { name: project, setup_type: 'Bounding Box', classes: ['one'], upload_id: null, target_fps: 5, org });
    await page.evaluate(async ([name, files]) => {
        const form = new FormData();
        for (const [i, file] of files.entries()) {
            const canvas = Object.assign(document.createElement('canvas'), { width: 320, height: 240 });
            const g = canvas.getContext('2d');
            g.fillStyle = ['#e5e7eb', '#dbeafe', '#dcfce7', '#fef3c7'][i];
            g.fillRect(0, 0, 320, 240);
            form.append('files', await new Promise((done) => { canvas.toBlob(done, 'image/png'); }), file);
        }
        await fetch(`/api/v1/projects/${encodeURIComponent(name)}/images`, { method: 'POST', body: form });
    }, [project, names]);
    return project;
}
