import { annotations, backToGrid, openImages, openPicture, preannotate, pressOn } from '../editing.mjs';
import { until } from '../stage.mjs';

const PICTURE = 'town-02.jpg';

export default {
    id: 'assist',
    title: 'Let a model go first',
    description: 'A detection model suggests boxes for every picture. You accept, reject or correct them.',
    projects: ['street'],
    async run(s) {
        const waiting = async () => (await s.api('iris', 'GET', '/projects/Street_Scenes/images?status=pre_annotated')).length;
        await s.as('iris');
        await openImages(s, 'Street_Scenes');
        await s.card('Suggestions for a whole project');
        await s.say('Nobody has annotated these pictures yet. <b>Pre-annotate</b> asks a model for suggestions.');
        await preannotate(s, 'RT-DETRv2 R18', 'RT-DETRv2 knows cars, buses and trucks. It runs on this computer.');
        await s.say('It goes over every picture in the background. The wait is cut short here.');
        await s.takes('every picture has suggestions', async () => await waiting() >= 9);
        await s.sees(s.button('With suggestions 9'));
        await s.spot(s.button('With suggestions 9'), 1300);
        await s.click(s.button('Dismiss'));
        await openPicture(s, PICTURE);
        await s.say('Its suggestions are dashed. Nothing counts until you decide.');
        const before = (await annotations(s, true)).length;
        await s.hold(900);
        await s.say('With the keys: <b>U</b> goes to the next one, <b>Y</b> accepts it, <b>N</b> rejects it.');
        await s.key('u', 'y', 'u', 'y');
        await until('two are accepted', async () => (await annotations(s)).length === 2);
        await s.click(s.button('Select'));
        await pressOn(s, 585, 53); // what it takes for a car behind the pillar
        await s.key('n');
        await until('one is rejected', async () => (await annotations(s, true)).length === before - 3);
        s.still();
        await s.say('This menu hides those that the model was less sure of.');
        await s.click(s.page.locator('#prediction-filter-toggle'), { settle: 500 });
        await s.slide(s.field('Minimum confidence'), 0.8);
        await s.slide(s.field('Minimum confidence'), 0.3);
        await s.key('Escape');
        await s.say('<b>Approve</b> keeps the suggestions that you see, and the picture is done.');
        await s.click(s.button('Approve'));
        await until('the picture is approved', async () => (await s.api('iris', 'GET', `/projects/Street_Scenes/images/${PICTURE}/annotations`)).reviewed);
        await backToGrid(s);
        await s.say('For all the others at once: <b>Accept suggestions</b>, from a confidence you choose.');
        await s.click(s.button('Accept suggestions'), { settle: 600 });
        await s.type(s.dialog().getByRole('spinbutton', { name: 'Minimum confidence' }), '0.6', { delay: 90 });
        await s.click(s.button('Accept', s.dialog()));
        await until('they are accepted', async () => await waiting() < 8);
        await s.hold(1200);
        await s.quiet();
        await s.say('What the model was sure of is accepted. The rest stay as suggestions in the pictures.', { all: true });
    },
};
