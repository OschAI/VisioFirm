import { annotations, classButton, openImages, pressOn, saved } from '../editing.mjs';
import { until } from '../stage.mjs';

const PICTURE = 'safari-01.jpg';

export default {
    id: 'segment',
    title: 'Outlines in one click',
    description: 'Click an object, and a segmentation model draws its outline. Correct it where it is off.',
    projects: ['animals'],
    async run(s) {
        await s.as('iris');
        await openImages(s, 'Animal_Shapes', PICTURE);
        await s.card('Click an object, get its shape');
        await s.say('This project asks for outlines. By hand, that is a point for every bend.');
        await s.click(s.button('One Click Annotation'));
        await s.say('<b>One Click Annotation</b> asks SAM 2.1, a segmentation model on this computer.');
        const things = s.seed.objects[PICTURE].toSorted((a, b) => b.width * b.height - a.width * a.height).slice(0, 2);
        for (const [at, thing] of things.entries()) {
            await s.click(classButton(s, thing.label), { settle: 200 });
            if (!at) await s.say('Pick the class, then click the animal.');
            await pressOn(s, ...thing.click);
            await s.takes('the outline is there', async () => (await annotations(s)).length > at);
            await s.hold(1300);
        }
        s.still();
        await s.say('Each click is a polygon. Select one to move its points, or to change its class.');
        await s.click(s.button('Select'));
        await pressOn(s, ...things[0].click);
        await s.hold(1300);
        await s.say('When the shapes are right, <b>Approve</b> marks the picture as done.');
        await s.click(s.button('Approve'));
        await saved(s);
        await s.hold(900);
    },
};
