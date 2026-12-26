import { annotations, classButton, openImages, saved } from '../editing.mjs';
import { until } from '../stage.mjs';

/** Where a point of the scan is on screen, as the editor frames a scene when it opens. */
const onScreen = (s, point) => s.page.evaluate(async (at) => {
    const three = await import('/dev/js/three.module.js');
    const stage = document.getElementById('view3d-stage');
    const { x, y, width, height } = document.querySelector('#view3d-stage > canvas').getBoundingClientRect();
    const info = await (await fetch(`/api/v1/projects/Showroom/scenes/${stage.dataset.scene}`)).json();
    const [low, high] = [new three.Vector3(...info.bounds_min), new three.Vector3(...info.bounds_max)];
    const up = new three.Vector3(...info.rotation.slice(3, 6)).negate();
    const forward = new three.Vector3(...info.rotation.slice(6, 9));
    const centre = low.clone().add(high).multiplyScalar(0.5);
    const size = low.distanceTo(high);
    const camera = new three.PerspectiveCamera(60, width / height, size / 2000, size * 20);
    camera.up.copy(up);
    camera.position.copy(centre).addScaledVector(up, size * 0.45).addScaledVector(forward, -size * 0.75);
    camera.lookAt(centre);
    camera.updateMatrixWorld();
    const seen = new three.Vector3(...at).project(camera);
    return { x: x + (seen.x + 1) / 2 * width, y: y + (1 - seen.y) / 2 * height };
}, point);

export default {
    id: 'scenes',
    title: '3D scans',
    description: 'Open a point cloud, look around in it, and put boxes around the objects.',
    projects: ['showroom'],
    async run(s) {
        await s.as('iris');
        await openImages(s, 'Showroom');
        await s.click('#image-grid .vb-cell .vb-thumb', { settle: 100 });
        await s.page.waitForFunction(() => document.getElementById('view3d-stage')?.dataset.scene);
        await s.sees(/600,000 points/);
        await s.click(s.button('3D box numbers')); // its panel lies over the scene
        await s.card('Boxes in a point cloud');
        await s.say('A point cloud of 600,000 points. VisioFirm found its floor, and set it level.');
        await s.hold(1200);
        await s.say('With <b>One Click 3D Box</b>, click an object, and then its class. No model is needed.');
        await s.click(s.button('One Click 3D Box'));
        let boxes = 0;
        for (const [name, tops] of Object.entries(s.seed.scene_objects).reverse()) {
            for (const top of tops) {
                boxes += 1;
                await s.press(await onScreen(s, top));
                await until(`the ${name} has a box`, async () => (await annotations(s)).length === boxes);
                await s.click(classButton(s, name), { settle: 200 });
                await until(`it is a ${name}`, async () => (await annotations(s)).at(-1).label === name);
                await s.hold(300);
            }
        }
        await s.say('Beside the scene are its top, side and front, to correct a box from there.');
        await s.spot('.box-views', 1800);
        s.still();
        await s.say('Its size and angle are numbers too, in metres.');
        await s.click(s.button('3D box numbers'));
        await s.spot('#view3d-panel', 1600);
        await s.say('Drag to turn the scene, and scroll to come closer.');
        const { x, y, width, height } = await s.page.locator('#view3d-stage > canvas').boundingBox();
        const at = (across, down) => ({ x: x + width * across, y: y + height * down });
        await s.click(s.button('Select'));
        await s.drag(at(0.12, 0.2), at(0.3, 0.26), 50);
        await s.hold(900);
        await s.say('<b>Approve</b> saves the boxes, and the scene is done.');
        await s.click(s.button('Approve'));
        await saved(s);
        await s.hold(900);
    },
};
