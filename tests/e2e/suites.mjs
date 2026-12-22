/**
 * Every browser suite and how long it takes, in seconds on a developer's
 * machine: what run.mjs shares out between its lanes. A suite with sessions
 * is run one session at a time, each on its own.
 */
export const SECONDS = {
    session: 22, threed: 33, scenes: 75, sharing: 8, assistant: 18, security: 14, ui: 8, settings: 20,
    workspaces: 13, semantic: 11, multiannot: 7, incidents: 5, feedback: 50, assignment: 8, tasks: 11, ocr: 10, w5: 6,
    w5v: 27, fields: 26, model: 16, analytics: 17, webhooks: 22, keyboard: 20,
    video: {
        'frames and timeline': 6, 'boxes and keyframes': 8, 'interpolation and OpenCV': 6, 'SAM 2.1 on one object': 20,
        'SAM 2.1 again, on two objects': 28, 'videos and labels in the sidebar': 2,
    },
    a11y: {
        'signed out': 10, dashboard: 19, settings: 37, admin: 20, 'image grid': 20, 'image editor': 31,
        'video and 3D': 14, 'no project': 3, 'a failing server': 27, 'a slow server': 27, 'the keyboard alone': 8, assistant: 5,
    },
    'keyboard-edges': {
        'edits around a save': 4, 'unsaved edits of each tab': 9, 'a video around a save': 6, 'video saves out of order': 19,
        'image saves out of order': 14, 'other layouts': 4, 'keys of a video with several tasks': 5, 'read-only tabs': 4,
        'nothing written, Bounding Box': 18, 'nothing written, Oriented Bounding Box': 18, 'nothing written, Segmentation': 18,
        'nothing written, Classification': 19, 'nothing written, Text Recognition (OCR)': 18, 'nothing written, keypoints': 19,
        'nothing written, polyline': 19, 'nothing written, point': 19,
        'attribute mode beside drawing and predictions': 4, 'OCR, keypoints and tasks': 5,
        'every action, boxes and outlines': 26, 'every action, classes, text and keypoints': 22, 'every action, lines and points': 20,
        'every action, label maps and 3D': 76, 'every action, videos': 23, 'a 3D scene at rest': 11, 'a small window': 36,
    },
};
