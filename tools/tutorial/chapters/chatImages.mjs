import { PREPARED, answered, ask, connect, openAssistant, takeChanges, untilDone } from '../asking.mjs';
import { annotations, openImages } from '../editing.mjs';
import { until } from '../stage.mjs';

const SAFARI = 'safari-01.jpg';
const BOATS = 'harbour-1.png';

export default {
    id: 'chatImages',
    title: 'Every kind of picture',
    description: 'The assistant suggests outlines, boxes, and one class for each picture.',
    projects: ['animals', 'animal_photos', 'harbour'],
    async run(s) {
        const suggested = (type) => until('it is in the editor', async () => (await annotations(s, true)).some((one) => !type || one.type === type));
        await connect(s);
        await s.as('iris');
        await openImages(s, 'Animal_Shapes', SAFARI);
        await s.card('Outlines, boxes and classes');
        await openAssistant(s);
        const [animal] = s.seed.objects[SAFARI].toSorted((a, b) => b.width * b.height - a.width * a.height);
        await s.say(`This project asks for outlines. The assistant asks SAM 2.1 for that of the ${animal.label}.`);
        await ask(s, `Outline the largest ${animal.label}.`, [['segment', { project: 'Animal_Shapes', image: SAFARI, points: [animal.click], save_as_prediction: animal.label }]],
            `Its outline is on the picture as a suggestion of "${animal.label}".`);
        await s.say(PREPARED, { all: true });
        await answered(s);
        await takeChanges(s);
        await suggested('polygon');
        s.still();
        await s.hold(1500);
        await openImages(s, 'Harbour', BOATS);
        await openAssistant(s);
        await s.say('This one asks for boxes. Grounding DINO looks for what the class is called.');
        await ask(s, 'Find the sailboats.', [['detect', { project: 'Harbour', image: BOATS, classes: ['sailboat'], save_as_predictions: true }]],
            'I put what the detector found on the picture. Please check it.');
        await answered(s);
        await takeChanges(s);
        await suggested();
        await s.say('It took a buoy for a sailboat. That is why you check what it suggests.', { all: true });
        await openImages(s, 'Animal_Photos');
        await openAssistant(s);
        await s.say('And here every picture gets one class. CLIP looks at them all.');
        await ask(s, 'Which animal is on each picture?', [['run_preannotation', { project: 'Animal_Photos', mode: 'clip' }]],
            'I started it for all pictures.');
        await answered(s);
        await untilDone(s, 'Done. Each picture has a class for you to check.');
        await s.sees(s.button('With suggestions 4'));
        await s.sees(/^Added \d+ suggestions/);
        await s.quiet();
        await s.say('Each picture now has a class as a suggestion, to accept or to change.', { all: true });
    },
};
