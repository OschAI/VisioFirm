import { goTo, openVideo, tracksAre, withTrack } from '../playing.mjs';

export default {
    id: 'tracks',
    title: 'Whole tracks',
    description: 'A tracker mixed up two cars. Split a track, merge two, and change the class of one.',
    projects: ['tracks'],
    async run(s) {
        await s.as('iris');
        await openVideo(s, 'Car_Park');
        await tracksAre(s, 'car #1', 'car #2', 'truck #1');
        await s.card('Split, merge and change the class');
        await s.say('Two cars in this clip, but three tracks. Something is mixed up.');
        await goTo(s, 27);
        await s.say('On frame 27, <b>car #1</b> is the white car. One frame later, it is the red one.');
        await s.spot('#track-names', 1200);
        await s.click(s.button('Next frame'));
        await s.hold(900);
        await s.say('Click the name of a track, and <b>split</b> it at this frame.');
        s.still();
        await withTrack(s, 'car #1', 'Split at frame 28');
        await tracksAre(s, 'car #1', 'car #2', 'car #3', 'truck #1');
        await s.say('Now <b>merge</b> the two halves of the white car. They become one track.');
        await withTrack(s, 'car #2', 'Merge into another track…');
        await s.pick(s.dialog().getByRole('combobox'), /^car #1/);
        await s.click(s.button('Merge', s.dialog()));
        await tracksAre(s, 'car #1', 'car #2', 'truck #1');
        await s.say('The start of the red car is called a truck. Give the whole track another <b>class</b>.');
        await withTrack(s, 'truck #1', 'Give it another class…');
        await s.click(s.button('Change class', s.dialog()));
        await tracksAre(s, 'car #1', 'car #2', 'car #3');
        await s.say('Merge that into the red car too, and there are two cars and two tracks.');
        await withTrack(s, 'car #2', 'Merge into another track…');
        await s.pick(s.dialog().getByRole('combobox'), /^car #3/);
        await s.click(s.button('Merge', s.dialog()));
        await tracksAre(s, 'car #1', 'car #2');
        await s.hold(900);
        await s.quiet();
        await s.say('Changed your mind? <b>Undo</b> takes back an edit of a track too.');
        await s.spot(s.button('Undo'), 1500);
    },
};
