import { imagePoint } from '../cinema.mjs';
import { annotations, classButton, foldPanel, openPicture, saved } from '../editing.mjs';
import { until } from '../stage.mjs';

const LIGHTHOUSE = [[120, 120], [207, 350]]; // where the sample's first picture has it

/** The tour's next step, once its light is on the control. */
async function step(s, title) {
    await s.sees(s.page.locator('.driver-popover-title', { hasText: title }));
    await s.hold(900);
}

export default {
    id: 'tour',
    title: 'The guided tour',
    description: 'A new account takes the tour, opens the sample project, and annotates a first picture in it.',
    projects: [],
    async run(s) {
        await s.as('mira');
        await s.open('/dashboard/', s.button('Take the tour'));
        await s.card('Your first minute in VisioFirm');
        await s.say('Mira is new here. The empty page offers a short tour.');
        await s.click(s.button('Take the tour'), { settle: 100 });
        await step(s, 'Start a project');
        await s.say('It lights one control at a time, and says what it is for.');
        for (const title of ['Alone or with others', 'Everything else', 'Come back any time']) {
            await s.click(s.button('Next', '.driver-popover'), { settle: 100 });
            await step(s, title);
        }
        await s.say('It ends with a <b>sample project</b>: drawings of a harbour to practise on.');
        await s.follow(s.button('Try a sample project', '.driver-popover'), '#image-grid .vb-cell:not(.is-loading)');
        await foldPanel(s);
        await openPicture(s, 'harbour-1.png');
        await s.say('The editor has a tour too. In this one, you do each step yourself.');
        await s.click(s.button('Tutorial'), { settle: 300 });
        await s.click(s.item(/Annotate a picture/), { settle: 100 });
        await step(s, 'Pick a tool');
        await s.click(s.button('Draw Rectangle'), { settle: 100 });
        await step(s, 'Say what it is');
        await s.say('Take the tool, pick the class, and draw a box around the lighthouse.');
        await s.click(classButton(s, 'lighthouse'), { settle: 100 });
        await step(s, 'Draw around it');
        const [from, to] = [await imagePoint(s.page, ...LIGHTHOUSE[0]), await imagePoint(s.page, ...LIGHTHOUSE[1])];
        await s.drag(from, to);
        await until('the lighthouse has a box', async () => (await annotations(s)).some(({ label }) => label === 'lighthouse'));
        await step(s, 'Check the suggestions');
        s.still();
        await s.say('The dashed boxes are suggestions, stored with the sample. No model runs here.');
        await s.click(s.button('Next', '.driver-popover'), { settle: 100 });
        await step(s, 'Keep it');
        await s.say('<b>Approve</b> saves the work, accepts the suggestions, and marks the picture as done.');
        await s.click(s.button('Approve'), { settle: 300 });
        await s.gone('.driver-popover');
        await saved(s);
        await s.say('The <b>Tutorial</b> button brings the tours back at any time.', { all: true });
    },
};
