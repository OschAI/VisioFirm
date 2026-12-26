import { PREPARED, answered, approve, ask, card, closeAssistant, connect, openAssistant, takeChanges, untilDone } from '../asking.mjs';
import { annotations, openImages } from '../editing.mjs';
import { goTo, openVideo } from '../playing.mjs';
import { until } from '../stage.mjs';

const PICTURE = 'depot-01.jpg';
const RED_CAR = [317, 217, 174, 213]; // on frame 30

export default {
    id: 'chatVideo',
    title: '3D and video, by asking',
    description: 'The assistant stands a box in metres in a photograph, and follows a car through a video.',
    projects: ['depth', 'clip'],
    async run(s) {
        const taxi = s.seed.objects[PICTURE].find(({ label, x, width }) => label === 'car' && x > 100 && x + width < 300);
        const [video] = await s.api('iris', 'GET', '/projects/Car_Park/videos');
        await s.api('iris', 'POST', `/projects/Street_Depth/images/${PICTURE}/depth`, {}); // the first one loads the model
        await connect(s);
        await s.as('iris');
        await openImages(s, 'Street_Depth', PICTURE);
        await s.takes('the depth is there', () => s.button('3D').isEnabled());
        await s.card('A box in metres, and a car on the move');
        await openAssistant(s);
        await s.say('In a 3D project, the assistant can stand a box around an object.');
        await ask(s, 'Put a 3D box around the taxi.',
            [['lift_box3d', { project: 'Street_Depth', image: PICTURE, bbox: [taxi.x, taxi.y, taxi.width, taxi.height], save_as_prediction: taxi.label }]],
            'The box of the taxi is a suggestion now, in metres.');
        await s.say(PREPARED, { all: true });
        await answered(s);
        await takeChanges(s);
        await until('the box is in the editor', async () => (await annotations(s, true)).some(({ type }) => type === 'box3d'));
        await closeAssistant(s);
        s.still();
        await s.hold(1500);
        await openVideo(s, 'Car_Park');
        await goTo(s, 30);
        await openAssistant(s);
        await s.say('In a video, it draws the car on one frame, and SAM 2.1 follows it from there.');
        const place = { project: 'Car_Park', video_id: video.id };
        await ask(s, 'Follow the red car from here to frame 44.', [
            ['set_frame_annotations', { ...place, frame: 30, annotations: [{ label: 'car', bbox: RED_CAR }] }],
            ['track_video', { ...place, start_frame: 30, end_frame: 44, method: 'sam2' }],
        ], 'The tracker is running.');
        await s.say('It would replace what is on the frame, so it asks first.');
        await s.spot(await card(s), 1200);
        await approve(s, 1);
        await card(s);
        await approve(s, 2);
        await answered(s);
        await untilDone(s, 'Done. Its boxes are suggestions on each frame.');
        await closeAssistant(s);
        await s.say('The dashed boxes are what it followed, frame by frame.');
        for (const frame of [32, 36, 40]) await goTo(s, frame);
        await s.hold(1200);
    },
};
