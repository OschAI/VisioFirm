import { suggest } from '../editing.mjs';

const CHECKED = Array.from({ length: 11 }, (_, at) => `street-${String(at + 1).padStart(2, '0')}.jpg`);

export default {
    id: 'evaluation',
    title: 'Evaluate a model',
    description: 'Compare what a model suggested with what people annotated, and see where it goes wrong.',
    projects: ['survey'],
    async run(s) {
        await suggest(s, 'City_Survey', CHECKED);
        await s.as('iris');
        await s.open('/projects/City_Survey/settings', s.link('Runs & evaluation'));
        await s.card('How good are its suggestions?');
        await s.say('RT-DETRv2 went over eleven pictures that people have annotated. <b>Runs &amp; evaluation</b> compares the two.');
        await s.follow(s.link('Runs & evaluation'), s.button('Evaluate'));
        await s.say('Every run is listed: the model, who started it, and how much it suggested.');
        await s.spot(s.page.getByRole('region', { name: 'Model runs' }), 1500);
        await s.say('Choose the run, and leave out what the model was not sure of.');
        const floor = s.page.getByRole('spinbutton', { name: 'Confidence floor' });
        await s.type(floor, '0.5', { delay: 120 });
        await s.click(s.button('Evaluate'));
        const result = s.page.getByRole('region', { name: 'Evaluation', exact: true });
        await s.takes('the evaluation is there', () => result.isVisible());
        await s.scroll(result.getByRole('table').first());
        await s.say('<b>Precision</b>: how many suggestions were right. <b>Recall</b>: how many objects it found.');
        s.still();
        await s.hold(2500);
        await s.say('The same for each class. Here you see which one needs more examples.');
        await s.scroll(result.getByRole('table').nth(1));
        await s.hold(2000);
        await s.say('Further down, every picture with what was missed, to open it and look.', { all: true });
        await s.scroll(result.getByRole('table').last());
        await s.hold(1500);
    },
};
