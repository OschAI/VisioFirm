import { MODEL, PREPARED, answered, ask, card, closeAssistant, decide, openAssistant, takeChanges } from '../asking.mjs';
import { annotations, openImages } from '../editing.mjs';
import { until } from '../stage.mjs';

const PICTURE = 'town-02.jpg';

export default {
    id: 'assistant',
    title: 'The assistant',
    description: 'Connect a language model, ask it to annotate, and decide on what it suggests.',
    projects: ['street'],
    async run(s) {
        await s.as('iris');
        await s.open('/settings/assistant', s.button('Add and test'));
        await s.card('Ask in plain words');
        await s.say('The assistant works with a model that you choose: on your own computer, or behind an API key.');
        const form = s.page.getByRole('region', { name: /Chat in VisioFirm/ });
        await s.type(s.field('Name', form), 'Local');
        await s.type(s.field('Model', form), MODEL, { delay: 40 });
        await s.type(s.field('Base URL', form), s.seed.llm, { delay: 15 });
        await s.click(s.button('Add and test'));
        await s.sees('#providers-feedback .vf-flash');
        await s.say(PREPARED, { all: true });
        await openImages(s, 'Street_Scenes', PICTURE);
        await openAssistant(s);
        await s.say('Say what you want, about the picture or the whole project.');
        await ask(s, 'Find the cars and buses on this picture.',
            [['detect', { project: 'Street_Scenes', image: PICTURE, classes: ['car', 'bus'], save_as_predictions: true }]],
            'Done. The cars and buses are on the picture as suggestions. Please check the small ones at the back.');
        await answered(s);
        await s.say('It calls a tool of VisioFirm, here a detector. You see each call.');
        await takeChanges(s);
        await until('the suggestions are in the editor', async () => (await annotations(s, true)).length > 0);
        s.still();
        await s.say('What it finds are suggestions. A person accepts them.', { all: true });
        await ask(s, 'Discard the suggestions of this picture.', [['discard_predictions', { project: 'Street_Scenes', images: [PICTURE] }]], 'All right, I left them as they are.');
        await s.say('Before it deletes anything it asks, and says how much it is.');
        await s.spot(await card(s), 1800);
        await decide(s, false);
        await s.say('Rejected, so nothing is deleted. This arrow would undo all that the conversation changed.');
        await s.spot(s.button('Undo everything this conversation changed'), 1600);
        await closeAssistant(s);
    },
};
