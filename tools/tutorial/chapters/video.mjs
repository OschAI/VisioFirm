import { boxOn, goTo, openVideo, track } from '../playing.mjs';
import { saved } from '../editing.mjs';

const RED_CAR = { 30: [317, 217, 174, 213], 46: [309, 33, 150, 235] };

export default {
    id: 'video',
    title: 'Video and tracks',
    description: 'Draw a box on two frames of a video, and let VisioFirm follow the object in between.',
    projects: ['clip'],
    async run(s) {
        await s.as('iris');
        await openVideo(s, 'Car_Park');
        await s.card('Draw on two frames, and fill those in between');
        await s.say('A video opens in a player, with its timeline below.');
        await s.click(s.button('Play / pause'));
        await s.hold(3200);
        await s.click(s.button('Play / pause'));
        await s.say('Go to a frame by its number, pick a class, and draw a box around the red car.');
        await goTo(s, 30);
        await s.click(s.button('car'));
        await boxOn(s, RED_CAR[30]);
        await s.key('i');
        await s.say('Draw it again a little later. These frames are <b>keyframes</b>: diamonds on the timeline.');
        await goTo(s, 46);
        await boxOn(s, RED_CAR[46]);
        await s.key('o');
        await s.say('The keys <b>I</b> and <b>O</b> marked the range. Now <b>Track</b> fills it.');
        await track(s, /^OpenCV/, 'The OpenCV tracker is quick. <b>SAM 2.1</b> is slower, and follows the outline.');
        await s.say('The dashed boxes are suggestions, frame by frame.');
        for (const frame of [34, 38]) await goTo(s, frame);
        s.still();
        await goTo(s, 42);
        await s.say('Do they follow the car? <b>Accept suggestions</b> makes them annotations.');
        await s.click(s.button('Accept suggestions'), { settle: 700 });
        await saved(s);
        await s.hold(1200);
        await s.quiet();
        await s.hold(600);
    },
};
