import { filter, openImages, openPicture, shown } from '../editing.mjs';
import { until } from '../stage.mjs';

export default {
    id: 'review',
    title: 'The review queue',
    description: 'Look at what a colleague annotated, send it back with a reason, or approve it and go on.',
    projects: ['survey'],
    async run(s) {
        await s.as('lena');
        await openImages(s, 'City_Survey');
        await s.card('A second pair of eyes on every picture');
        await s.say('In this project, every picture is reviewed by somebody else before it is done.');
        await filter(s, /^Needs review/, 2);
        await s.say('<b>Needs review</b> shows the pictures that wait for Lena.');
        await openPicture(s, 'street-10.jpg');
        await s.say('The boxes are good, but the car in front is missing. <b>Send back</b> asks for a reason.');
        await s.click(s.button('Send back'), { settle: 600 });
        await s.click(s.page.locator('#reject-categories [data-category="missing_object"]'));
        await s.type('#reject-comment', 'Please add the car in front.', { delay: 35 });
        s.still();
        await s.hold(700);
        await s.click(s.page.locator('#reject-form button[type="submit"]'), { settle: 300 });
        await shown(s, 'street-11.jpg');
        await s.say('The next one opens by itself. This one is right: <b>Approve &amp; next</b>.');
        await s.click(s.button('Approve & next'), { settle: 700 });
        const stage = async (shot) => (await s.api('iris', 'GET', '/projects/City_Survey/images/page?limit=50')).items.find((one) => one.filename === shot).stage;
        await until('one is sent back and the other is done', async () => await stage('street-10.jpg') === 'rework' && await stage('street-11.jpg') === 'done');
        await s.as('noah');
        await openImages(s, 'City_Survey');
        await s.say('Whoever annotated the first one finds it in <b>My queue</b> again, with the comment.');
        await filter(s, /^My queue/, 6);
        await openPicture(s, 'street-10.jpg');
        await s.click(s.button(/^Comments/));
        await s.sees(/Please add the car in front/);
        await s.hold(1500);
    },
};
