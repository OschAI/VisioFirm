export default {
    id: 'project',
    title: 'Project settings',
    description: 'Write a guide, change the classes, ask for details, and decide how the team works.',
    projects: ['pilot'],
    async run(s) {
        const region = (name) => s.page.getByRole('region', { name });
        const part = (name) => s.link(name, s.page.getByRole('navigation', { name: 'Project settings' }));
        await s.as('iris');
        await s.open('/dashboard/', '.project-card');
        await s.card('Guide, classes, details and team');
        await s.say('The gear on a project opens its settings.');
        await s.follow(s.link('Settings of Pilot Run'), region(/General/));
        await s.say('Write down what to annotate. People and agents read the same guide.');
        await s.type(s.field('Labelling guide'), 'car: any car, van or taxi. Skip those smaller than a finger.', { delay: 25 });
        await s.click(s.button('Save', region(/General/)));
        await s.say('A class can be added or renamed at any time. Its annotations follow.');
        await s.click(part('Classes'), { settle: 700 });
        await s.type(s.field('New classes'), 'bus', { delay: 90 });
        await s.click(s.button('Add', region(/^\W*Classes/)));
        await s.sees(s.field('Rename bus'));
        await s.say('Under <b>Tasks &amp; fields</b>, a class can ask for more, such as a colour.');
        await s.click(part('Tasks & fields'), { settle: 700 });
        await s.scroll(s.button('Add attribute to car'));
        await s.click(s.button('Add attribute to car'), { settle: 600 });
        const dialog = s.dialog();
        await s.type(s.field('Name', dialog), 'colour', { delay: 70 });
        await s.pick(dialog.getByRole('combobox', { name: 'Type' }), 'Choice');
        await s.type(s.field('Values', dialog), 'white, yellow, grey, other', { delay: 40 });
        s.still();
        await s.click(dialog.locator('button[type="submit"]'), { settle: 500 });
        await s.sees(s.page.locator('#schema-status', { hasText: 'version 3' }));
        await s.say('<b>Team workflow</b> decides who looks at a picture before it is done.');
        await s.click(part('Team workflow'), { settle: 800 });
        const team = region(/Team workflow/);
        await s.click(s.button('Every image', team));
        await s.click(s.button('Save', team));
        await s.hold(1500);
    },
};
