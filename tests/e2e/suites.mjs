/**
 * Every browser suite and how long it takes, in seconds on a developer's
 * machine: what run.mjs shares out between its lanes. A suite with sessions
 * is run one session at a time, each on its own.
 */
export const SECONDS = {
    session: 22, video: 50, threed: 33, scenes: 75, sharing: 8, assistant: 18, security: 14, ui: 8, settings: 20,
    workspaces: 13, semantic: 11, multiannot: 7, incidents: 5, feedback: 50, assignment: 8, tasks: 11, ocr: 10, w5: 6,
    w5v: 27, fields: 26, model: 16, analytics: 17, webhooks: 22, keyboard: 20,
    a11y: {
        'signed out': 10, dashboard: 19, settings: 37, admin: 20, 'image grid': 20, 'image editor': 31,
        'video and 3D': 14, 'no project': 3, 'a failing server': 27, 'a slow server': 27, 'the keyboard alone': 8, assistant: 5,
    },
    'keyboard-edges': {
        'edits around a save': 6, 'unsaved edits of each tab': 9, 'a video around a save': 7, 'video saves out of order': 20,
        'image saves out of order': 17, 'other layouts': 5, 'keys of a video with several tasks': 5, 'read-only tabs': 4,
        'nothing written, boxes and outlines': 60, 'nothing written, classes, text and keypoints': 57, 'nothing written, lines and points': 36,
        'attribute mode beside drawing and predictions': 9, 'OCR, keypoints and tasks': 6,
        'every action, boxes and outlines': 27, 'every action, classes, text and keypoints': 26, 'every action, lines and points': 21,
        'every action, label maps and 3D': 70, 'every action, videos': 24, 'a 3D scene at rest': 15, 'a small window': 38,
    },
};
