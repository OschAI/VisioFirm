import { imagePoint } from '../cinema.mjs';
import { annotations, classButton, openImages, saved } from '../editing.mjs';

export default {
    id: 'threeD',
    title: '3D boxes from a photograph',
    description: 'A model estimates how far away everything is, and one click stands a box in metres around an object.',
    projects: ['depth'],
    async run(s) {
        const PICTURE = 'depot-01.jpg';
        const [vehicle] = s.seed.objects[PICTURE].filter(({ label }) => label !== 'person').toSorted((a, b) => b.width * b.height - a.width * a.height);
        await s.as('iris');
        await s.api('iris', 'POST', `/projects/Street_Depth/images/${PICTURE}/depth`, {}); // the first one loads the model
        await openImages(s, 'Street_Depth', PICTURE);
        await s.takes('the depth is there', () => s.button('Depth').isEnabled());
        await s.card('Boxes in metres, from one picture');
        await s.say('One photograph, three views. MoGe-2, a depth model, says how far away each pixel is.');
        await s.click(s.button('Depth'));
        await s.hold(2200);
        await s.say('Back on the picture, <b>One Click 3D Box</b> needs a click on the object.');
        await s.click(s.button('Image'));
        await s.click(classButton(s, vehicle.label), { settle: 200 });
        await s.click(s.button('One Click 3D Box'));
        await s.press(await imagePoint(s.page, ...vehicle.click));
        await s.takes('the box is there', async () => (await annotations(s)).some(({ type }) => type === 'box3d'));
        await s.say('It finds the outline, and the depth turns that into a box.');
        await s.hold(1500);
        await s.say('In <b>3D</b> you see how it stands. Drag to look from another side.');
        await s.click(s.button('3D'));
        const canvas = await (await s.sees('#view3d-stage > canvas')).boundingBox();
        await s.hold(1200);
        const at = (across, down) => ({ x: canvas.x + canvas.width * across, y: canvas.y + canvas.height * down });
        await s.drag(at(0.55, 0.55), at(0.36, 0.5), 50);
        await s.hold(900);
        s.still();
        await s.say('Its length, width and height are in metres, and you can correct them.');
        await s.spot('#view3d-panel', 1800);
        await s.click(s.button('Approve'));
        await saved(s);
    },
};
