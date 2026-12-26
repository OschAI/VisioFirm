import { PREPARED, answered, ask, card, closeAssistant, connect, decide, openAssistant } from '../asking.mjs';
import { foldPanel } from '../editing.mjs';

const PROJECT = 'Street_Cars';

/** What the assistant would say of the counts that `class_balance` gives it. */
function described({ classes }) {
    const counted = classes.map(({ label, instances }) => [label, instances]).toSorted((a, b) => b[1] - a[1]);
    const [[most, many], [fewest, few]] = [counted[0], counted.at(-1)];
    return `Not quite. "${most}" has the most annotations, ${many}, and "${fewest}" the fewest, ${few}. More pictures with a ${fewest} would help.`;
}

export default {
    id: 'chatProjects',
    title: 'A project from the chat',
    description: 'Give the assistant an archive, and it makes a project of it, looks at its classes, and changes them.',
    projects: ['dataset'],
    async run(s) {
        await connect(s);
        await s.as('iris');
        await s.open('/dashboard/', s.button('Open the assistant'));
        await s.card('Create it, ask about it, change it');
        await openAssistant(s);
        await s.say('Attach pictures, or an archive with its annotations. The model reads their names, not the files.');
        const uploaded = s.page.waitForResponse((answer) => /\/uploads$/.test(new URL(answer.url()).pathname) && answer.request().method() === 'POST');
        await s.page.locator('.vf-assistant-actions input[data-files]').setInputFiles(s.seed.street_zip);
        const { upload_id: upload } = await (await uploaded).json();
        await s.sees(/1 file attached/);
        await ask(s, 'Make a project "Street Cars" of this, with boxes for car, bus, truck and person.',
            [['create_project', { name: 'Street Cars', setup_type: 'Bounding Box', classes: ['car', 'bus', 'truck', 'person'], upload_id: upload }]],
            'The project "Street Cars" is ready, with the pictures and the annotations of your archive.');
        await s.say(PREPARED, { all: true });
        await answered(s);
        await s.takes('the archive is imported', async () => (await s.api('iris', 'GET', `/projects/${PROJECT}/images`)).length === 9);
        await s.follow(s.link('Street Cars', '.projects-grid'), '#image-grid .vb-cell:not(.is-loading)');
        await foldPanel(s);
        await s.say('Here it is, with the pictures and the annotations that were in the archive.');
        await s.hold(900);
        await openAssistant(s);
        const balance = await s.api('iris', 'GET', `/projects/${PROJECT}/class-balance`);
        await ask(s, 'Are the classes balanced?', [['class_balance', { project: PROJECT }]], described(balance));
        await answered(s);
        await s.say('It can count the annotations of each class, and tell you what is missing.');
        s.still();
        await s.hold(1800);
        await s.say('Adding a class just happens. Deleting one with its annotations waits for you.');
        await ask(s, 'Delete the class person, with its annotations.', [['delete_class', { project: PROJECT, name: 'person', delete_annotations: true }]],
            'The class "person" and its annotations are deleted.');
        await s.spot(await card(s), 2000);
        await decide(s);
        await closeAssistant(s);
        await s.hold(900);
    },
};
