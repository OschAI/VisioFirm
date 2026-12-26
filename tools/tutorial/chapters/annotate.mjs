import { annotations, backToGrid, box, classButton, filter, openImages, openPicture, pressMiddle, saved } from '../editing.mjs';
import { until } from '../stage.mjs';

export default {
    id: 'annotate',
    title: 'Annotate by hand',
    description: 'Draw boxes, correct a class, undo, and approve a picture when it is done. Edits save themselves.',
    projects: ['street'],
    async run(s) {
        const picture = 'town-02.jpg';
        const things = s.seed.objects[picture];
        const [bus] = things.filter(({ label }) => label === 'bus');
        const cars = things.filter(({ label }) => label === 'car');
        await s.as('iris');
        await openImages(s, 'Street_Scenes');
        await s.card('Draw, correct and approve');
        await s.say('A project opens on its pictures. The buttons above count what is done and what is left.');
        await s.spot(s.page.getByRole('group', { name: 'Show' }), 1200);
        await s.type(s.field('Search filenames'), '02', { delay: 120 });
        await until('one picture is found', async () => await s.page.locator('#image-grid .vb-cell:visible').count() === 1);
        await s.say('Search for a name, or filter. Then open a picture.');
        await openPicture(s, picture);
        await s.say('Take the rectangle, pick a class, and drag a box around the object.');
        await s.click(s.button('Draw Rectangle'));
        await s.click(classButton(s, 'bus'));
        await box(s, bus);
        for (const car of cars.slice(0, 2)) {
            await s.click(classButton(s, car === cars[0] ? 'car' : 'truck'), { settle: 200 });
            await box(s, car);
        }
        await s.say('That last one is a car, not a truck. Select it and click the right class.');
        await s.click(s.button('Select'));
        await pressMiddle(s, cars[1]);
        await s.click(classButton(s, 'car'));
        await until('it is a car', async () => (await annotations(s)).filter(({ label }) => label === 'car').length === 2);
        await s.say('<b>Undo</b> takes a step back, and <b>Redo</b> does it again.');
        await s.click(s.button('Undo Last Action'));
        await until('it is undone', async () => (await annotations(s)).some(({ label }) => label === 'truck'));
        await s.click(s.button('Redo'));
        await until('it is done again', async () => (await annotations(s)).every(({ label }) => label !== 'truck'));
        s.still();
        await s.say('There is no need to save: each edit saves itself a moment later.');
        await s.spot(await saved(s), 1300);
        await s.say('<b>Objects</b> lists what is on the picture. Pick one there, hide it, or lock it.');
        await s.click(s.button('Objects'), { settle: 600 });
        await s.click(s.button('Hide bus #1'), { settle: 900 });
        await s.click(s.button('Show bus #1'), { settle: 300 });
        await s.say('<b>Approve</b> says that the picture is done. It is a decision of its own.');
        await s.click(s.button('Approve'));
        await until('the picture is approved', async () => (await s.api('iris', 'GET', `/projects/Street_Scenes/images/${picture}/annotations`)).reviewed);
        await backToGrid(s);
        await s.say('Back on the grid, <b>Annotated</b> shows the pictures that are done.');
        await filter(s, /^Annotated/, 1);
        await s.sees(s.button('Annotated 1'));
        await s.hold(1200);
    },
};
