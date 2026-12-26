import { Terminal } from '../terminal.mjs';

export default {
    id: 'versions',
    title: 'Saved versions',
    description: 'Record the annotations as a version, give it a name, and see later what has changed since.',
    projects: ['survey'],
    async run(s) {
        const terminal = new Terminal(s, 'iris');
        await terminal.open('City Survey');
        await s.card('Know what a model was trained on');
        await s.say('Annotations change every day. A <b>version</b> is how they were at one moment.');
        await terminal.run('visiofirm clone City_Survey survey', /Cloned/);
        await terminal.run('cd survey');
        await s.say('On the command line, <b>commit</b> records one, with a message.');
        await terminal.run('visiofirm commit -m "First reviewed pictures"', /First reviewed/);
        await s.say('A <b>tag</b> gives it a name that stays.');
        await terminal.run('visiofirm tag v1.0', /v1\.0/);
        await s.api('noah', 'PUT', '/projects/City_Survey/images/street-12.jpg/annotations', {
            annotations: s.seed.objects['street-12.jpg'].filter(({ label }) => ['car', 'bus', 'truck', 'person'].includes(label))
                .map(({ label, x, y, width, height }) => ({ label, bbox: [x, y, width, height] })),
        });
        await s.say('Meanwhile, a colleague annotates one more picture. <b>diff</b> shows what is new since the tag.');
        await terminal.run('visiofirm diff v1.0', /added: [1-9]/);
        s.still();
        await s.say('The tag has not moved. <b>pull</b> brings back those same annotations.');
        await terminal.run('visiofirm pull --ref v1.0', /v1\.0/);
        await terminal.run('visiofirm log', /v1\.0/);
        await s.hold(1200);
    },
};
