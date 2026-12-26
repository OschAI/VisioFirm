import { imagePoint } from '../cinema.mjs';
import { classButton, openImages, openPicture, preannotate, pressOn, saved } from '../editing.mjs';

const PICTURE = 'corner-01.jpg';

export default {
    id: 'semantic',
    title: 'A class for every pixel',
    description: 'A scene model paints a first map. Correct it with one click, the fill and the brush.',
    projects: ['semantic'],
    async run(s) {
        await s.as('iris');
        await openImages(s, 'Street_Labels');
        await s.card('Semantic segmentation');
        await s.say('Here every pixel gets a class: road, sky, building, car. A model can go first.');
        await preannotate(s, 'UperNet ConvNeXt-T', 'UperNet knows 150 classes. Those with a name like yours are kept.');
        await s.takes('every picture has a map', async () => (await s.api('iris', 'GET', '/projects/Street_Labels/images?status=pre_annotated')).length === 4);
        await s.click(s.button('Dismiss', '.vf-tray'));
        await openPicture(s, PICTURE);
        await s.say('Its map is a suggestion, and drawn fainter. <b>Approve</b> it, then correct what is wrong.');
        await s.click(s.button('Approve'));
        await saved(s);
        await s.say('<b>One Click Fill</b> paints a whole object in the class you picked.');
        await s.click(s.button('One Click Fill'));
        await s.click(classButton(s, 'car'), { settle: 200 });
        await pressOn(s, 190, 350);
        await s.takes('the van is painted', () => s.page.evaluate(() => !document.querySelector('[aria-busy="true"]')));
        await s.hold(1200);
        await s.say('<b>Fill</b> closes a gap that the model left.');
        await s.click(s.button('Fill'));
        await s.click(classButton(s, 'road'), { settle: 200 });
        await pressOn(s, 515, 450);
        await s.hold(900);
        await s.say('The <b>Brush</b> paints by hand. <b>Unpainted only</b> keeps it off what has a class.');
        await s.click(s.button('Brush'));
        await s.click(s.field('Unpainted only'));
        await s.click(classButton(s, 'tree'), { settle: 200 });
        for (const down of [80, 91, 102]) await s.drag(await imagePoint(s.page, 470, down), await imagePoint(s.page, 622, down), 40);
        await s.hold(700);
        s.still();
        await s.say('Fade the map to see the picture under it.');
        await s.slide(s.field('Opacity'), 0.65);
        await s.slide(s.field('Opacity'), 0.15);
        await s.click(s.button('Save'));
        await saved(s);
    },
};
