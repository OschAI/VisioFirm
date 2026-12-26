/**
 * What the guided tours say. This is the only file to open to change a
 * sentence, or to add, move or remove a step.
 *
 * `target` is the name a control carries in the page: data-tour="...". A step
 * follows its control wherever it is moved to, and is passed over where the
 * control is absent or hidden. Never name a class, an id or a place here.
 *
 * `until` makes a step hands-on: it goes on when the person has done it. Next
 * works all the same, for those who only look.
 *
 * `changes` marks a step that changes the project: it is left out for people
 * who can only look. `own` is said instead of `text` in a project that is not
 * the sample, where the step then does not ask to be tried.
 *
 * Short, plain sentences: one or two for each step.
 */
import type { Deed, View } from '../core/tourHooks.js';

export type TourName = 'dashboard' | 'image' | 'scene' | 'video' | 'review';

export interface Step {
    target: string;
    title: string;
    text: string;
    until?: 'click' | Deed;
    changes?: true;
    own?: string;
    /** A button in the bubble that opens the sample project. */
    offersSample?: true;
}

export interface Tour {
    /** Its line in the Tutorial menu. */
    name: string;
    /** The view its targets are in, where a page has several. */
    view?: View;
    steps: readonly Step[];
}

export const TOURS: Record<TourName, Tour> = {
    dashboard: {
        name: 'Your projects',
        steps: [
            {
                target: 'new-project',
                title: 'Start a project',
                text: 'A project holds your pictures, videos or 3D scans, and what you annotate in them. You make one here.',
            },
            {
                target: 'project',
                title: 'Open a project',
                text: 'Click a project to work in it. The bar shows how much of it is done.',
            },
            {
                target: 'workspace',
                title: 'Alone or with others',
                text: 'Personal is only yours. In a workspace you share, everyone sees the same projects.',
            },
            {
                target: 'menu',
                title: 'Everything else',
                text: 'Your latest projects, your settings and the full guide are in this menu.',
            },
            {
                target: 'tutorial',
                title: 'Come back any time',
                text: 'This button shows you around every page that has a tour. A sample project is a good place to try things: nothing in it matters.',
                offersSample: true,
            },
        ],
    },

    image: {
        name: 'Annotate a picture',
        view: 'editor',
        steps: [
            {
                target: 'draw-tool',
                title: 'Pick a tool',
                text: 'This is the tool you draw with. Click it to take it in hand.',
                until: 'click',
                changes: true,
            },
            {
                target: 'classes',
                title: 'Say what it is',
                text: 'These are the names you can give. Click the one that fits.',
                until: 'click',
                changes: true,
            },
            {
                target: 'box-canvas',
                title: 'Draw around it',
                text: 'Press in one corner of the object, drag to the opposite one and let go. Scroll to look closer.',
                until: 'drawn',
                changes: true,
            },
            {
                target: 'other-canvas',
                title: 'Mark it',
                text: 'Mark the object in the picture with the tool you took. Scroll to look closer.',
                until: 'drawn',
                changes: true,
            },
            {
                target: 'view-switch',
                title: 'See it in depth',
                text: 'Switch between the picture, its depth and a 3D view to check that a box sits where it should.',
            },
            {
                target: 'suggestions',
                title: 'Check the suggestions',
                text: 'Shapes with a dashed outline are suggestions. Here you choose which of them you see.',
            },
            {
                target: 'approve',
                title: 'Keep it',
                text: 'Approve saves your work and accepts the suggestions you see. The picture is then done.',
                own: 'When you are happy with a picture, Approve saves it, accepts the suggestions you see and marks it as done. No need to press it now.',
                until: 'approved',
                changes: true,
            },
        ],
    },

    scene: {
        name: 'Annotate a 3D scene',
        view: 'editor',
        steps: [
            {
                target: 'scene',
                title: 'Look around',
                text: 'Drag to turn the scene, scroll to come closer, and drag with the right button to move along.',
                until: 'turned',
            },
            {
                target: 'one-click',
                title: 'Let it find the size',
                text: 'With this tool one click is enough: the box is fitted to the object for you.',
                until: 'click',
                changes: true,
            },
            {
                target: 'scene',
                title: 'Click an object',
                text: 'Click the middle of something you want to annotate. A box appears around it.',
                until: 'drawn',
                changes: true,
            },
            {
                target: 'box-numbers',
                title: 'Make it exact',
                text: 'The size, place and angle of the box you picked are here, to correct by hand.',
                changes: true,
            },
            {
                target: 'approve',
                title: 'Keep it',
                text: 'Approve saves your boxes and marks the scene as done.',
                own: 'When you are happy with a scene, Approve saves your boxes and marks it as done. No need to press it now.',
                until: 'approved',
                changes: true,
            },
        ],
    },

    video: {
        name: 'Annotate a video',
        steps: [
            {
                target: 'timeline',
                title: 'Find the moment',
                text: 'The whole video lies along this line. Click it to go to another moment.',
                until: 'click',
            },
            {
                target: 'draw-tool',
                title: 'Pick a tool',
                text: 'This is the tool you draw with. Click it to take it in hand.',
                until: 'click',
                changes: true,
            },
            {
                target: 'classes',
                title: 'Say what it is',
                text: 'These are the names you can give. Click the one that fits before you draw.',
                until: 'click',
                changes: true,
            },
            {
                target: 'box-canvas',
                title: 'Draw around it',
                text: 'Press in one corner of the object, drag to the opposite one and let go.',
                until: 'drawn',
                changes: true,
            },
            {
                target: 'other-canvas',
                title: 'Mark it',
                text: 'Mark the object in the picture with the tool you took.',
                until: 'drawn',
                changes: true,
            },
            {
                target: 'track',
                title: 'Let it follow',
                text: 'You need not draw on every frame. Track follows what you drew through the part of the video you choose.',
                changes: true,
            },
            {
                target: 'save',
                title: 'Save your work',
                text: 'Your work is also saved as you go. This button saves it now.',
                until: 'saved',
                changes: true,
            },
            {
                target: 'export',
                title: 'Take it with you',
                text: 'When you are done, this saves your annotations as a file other tools can read.',
            },
        ],
    },

    review: {
        name: 'Review and export',
        view: 'pictures',
        steps: [
            {
                target: 'status',
                title: 'See what is left',
                text: 'Choose which pictures to show: all of them, or only those still waiting for you.',
                until: 'click',
            },
            {
                target: 'picture',
                title: 'Look at one',
                text: 'Each card shows how far a picture is. Click one to open it and correct it.',
            },
            {
                target: 'accept-suggestions',
                title: 'Accept many at once',
                text: 'If the suggestions are good, accept every one the model was sure of in a single go.',
                changes: true,
            },
            {
                target: 'analytics',
                title: 'Follow the progress',
                text: 'Charts of how much is done, by whom, and which names are still rare.',
            },
            {
                target: 'export',
                title: 'Take it with you',
                text: 'Export saves your annotations as files that training tools can read. You can do it again at any time.',
                until: 'click',
            },
        ],
    },
};
