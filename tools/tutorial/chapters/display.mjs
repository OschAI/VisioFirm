import { openImages, suggest } from '../editing.mjs';

const PICTURE = 'street-04.jpg';

export default {
    id: 'display',
    title: 'Display settings',
    description: 'Fade, thicken or dash the shapes to see the picture under them. The annotations stay as they are.',
    projects: ['survey'],
    async run(s) {
        await suggest(s, 'City_Survey', [PICTURE]);
        await s.as('iris');
        await openImages(s, 'City_Survey', PICTURE);
        await s.card('How the editor draws, for you alone');
        await s.say('Solid shapes are annotations. Dashed ones are suggestions.');
        await s.hold(600);
        await s.say('<b>Display</b> changes how they are drawn, and nothing else.');
        await s.click(s.button('Display'), { settle: 600 });
        const panel = '#display-panel';
        await s.say('Fade the annotations, or make their lines thicker.');
        await s.slide(`${panel} input[data-pref="annotation_opacity"]`, 0.25);
        await s.slide(`${panel} input[data-pref="annotation_thickness"]`, 0.6);
        s.still();
        await s.say('The suggestions can be dotted or solid instead.');
        for (const outline of ['Dotted', 'Solid', 'Dashed']) await s.click(s.button(outline, panel), { settle: 800 });
        await s.key('Escape');
        await s.say('It applies at once, and goes with your account to every computer.');
        await s.click(s.button('Menu'), { settle: 600 });
        await s.follow(s.link('Settings'), s.page.getByRole('heading', { name: 'Annotation display' }));
        await s.say('The settings have the rest: names, handles, the crosshair, autosave.');
        await s.scroll(s.page.getByRole('heading', { name: 'Editing' }));
        await s.hold(1500);
        await s.say('<b>Reset to defaults</b> takes it all back.');
        await s.scroll(s.button('Reset to defaults'));
        await s.click(s.button('Reset to defaults'));
        await s.hold(900);
    },
};
