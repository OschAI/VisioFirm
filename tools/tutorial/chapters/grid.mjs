import { PREPARED, answered, ask, card, closeAssistant, connect, decide, openAssistant, untilDone } from '../asking.mjs';
import { openImages } from '../editing.mjs';

const PROJECT = 'City_Survey';

export default {
    id: 'grid',
    title: 'A whole project at once',
    description: 'Ask the assistant for suggestions on every picture, then remove one class from all of them.',
    projects: ['survey_unlabelled'],
    async run(s) {
        await connect(s);
        await s.as('iris');
        await openImages(s, PROJECT);
        await s.card('The assistant on every picture');
        await s.say('Sixteen pictures, and nobody has annotated them yet.');
        await openAssistant(s);
        await ask(s, 'Suggest annotations on every picture, for all classes.', [['run_preannotation', { project: PROJECT }]],
            'I started it. It goes on in the background.');
        await s.say(PREPARED, { all: true });
        await answered(s);
        await untilDone(s, 'Done. The suggestions wait for you on each picture.');
        await s.say('Grounding DINO went over the project. The wait is cut short here.');
        await s.sees(/^Added \d+ suggestions/);
        await s.quiet();
        await closeAssistant(s);
        await s.sees(s.button(/^With suggestions 1\d/));
        await s.spot(s.page.getByRole('group', { name: 'Show' }), 1500);
        s.still();
        await openAssistant(s);
        await s.say('Say what should go, and it shows what that means before it does it.');
        await ask(s, 'Remove all suggestions of a person. Keep the vehicles.', [['discard_predictions', { project: PROJECT, classes: ['person'] }]],
            'The suggestions of people are gone. Those of cars, buses and trucks are still there.');
        await s.spot(await card(s), 2200);
        await s.say('One <b>Approve</b>, and it is done on every picture.');
        await decide(s);
        await s.hold(1500);
    },
};
