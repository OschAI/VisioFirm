import { readdirSync } from 'node:fs';
import { join } from 'node:path';

export default {
    id: 'create',
    title: 'Create a project',
    description: 'Choose what you want to annotate, name the classes, add your pictures, and share the project.',
    projects: ['dataset'],
    async run(s) {
        await s.as('iris');
        await s.open('/dashboard/', s.link('New project'));
        await s.card('What you annotate, its classes and its pictures');
        await s.say('Every dataset starts with a project.');
        await s.follow(s.link('New project'), s.field(/^Project name/));
        const types = s.page.getByRole('complementary', { name: 'Project types' });
        await s.say('On the left are the types of project, for pictures, 3D and video.');
        await s.click(s.button('Instance segmentation', types));
        await s.sees(s.page.getByRole('heading', { name: 'Instance segmentation' }));
        await s.say('The preview shows what a type draws, and the formats it exports.');
        await s.hold(900);
        await s.click(s.button(/^Several tasks/, types));
        await s.sees(s.page.getByRole('heading', { name: 'Several tasks' }));
        await s.say('<b>Several tasks</b> asks for more than one thing in a picture, such as boxes and the weather.');
        await s.say('The templates above come with classes and questions of their own.');
        await s.spot(s.page.getByRole('group', { name: 'Templates' }), 1300, { pad: 2 });
        await s.click(s.button('Object detection', types));
        await s.say('Here, boxes are enough. Give the project a name, and begin in your own workspace.');
        await s.type(s.field(/^Project name/), 'Street Scenes');
        await s.pick(s.page.getByRole('combobox', { name: 'Workspace' }), 'My workspace');
        await s.say('Then its classes: type them, or pick them from the list.');
        await s.type(s.field(/^Classes/), 'car, truck');
        await s.type(s.field('Filter COCO classes'), 'bus', { delay: 90 });
        await s.click(s.button('bus', s.page.getByRole('group', { name: 'COCO classes' })));
        await s.say('Now the pictures: single files, a folder, or an archive with its annotations.');
        await s.scroll(s.button('choose a folder'));
        const folder = s.seed.street_dir;
        await s.page.setInputFiles('#create-zone input[data-files]', readdirSync(folder).map((name) => join(folder, name)));
        await s.sees(/ready to import/);
        s.still();
        await s.hold(900);
        await s.follow(s.button('Create project'), '#image-grid .vb-cell:not(.is-loading)');
        await s.say('The project opens on its pictures, ready to be annotated.');
        await s.spot('#image-grid', 1500, { pad: 0 });
        await s.follow(s.link('Dashboard'), s.link('Street Scenes'));
        await s.say('It is on the dashboard too. Only you see it, until you <b>share</b> it with a workspace.');
        await s.click(s.button('Actions of Street Scenes'), { settle: 300 });
        await s.click(s.item('Share'), { settle: 1200 });
        await s.click(s.button('Share', s.dialog()));
        await s.sees(s.dialog().getByRole('list', { name: 'Members' }));
        await s.say('Now all members of Field Lab see it. You can invite more people here.');
        await s.hold(1200);
        await s.follow(s.button('Close', s.dialog()), s.link('Street Scenes'));
        await s.spot('.project-card', 1300);
    },
};
